"""Reliable task queue with persistence, retries, and dead letter handling."""
import asyncio
import json
import logging
import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from enum import Enum
import redis.asyncio as redis
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, CrawlStatus
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class TaskStatus(Enum):
    """Task execution status."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"

@dataclass
class ReliableTask:
    """A reliable task with persistence and retry capabilities."""
    task_id: str
    task_name: str
    args: tuple = field(default_factory=tuple)
    kwargs: dict = field(default_factory=dict)
    priority: int = 0  # Higher = more priority
    max_retries: int = 3
    retry_count: int = 0
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    status: TaskStatus = TaskStatus.PENDING
    error: Optional[str] = None
    worker_id: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert task to dictionary for serialization."""
        return {
            'task_id': self.task_id,
            'task_name': self.task_name,
            'args': self.args,
            'kwargs': self.kwargs,
            'priority': self.priority,
            'max_retries': self.max_retries,
            'retry_count': self.retry_count,
            'created_at': self.created_at,
            'started_at': self.started_at,
            'completed_at': self.completed_at,
            'status': self.status.value,
            'error': self.error,
            'worker_id': self.worker_id
        }

    @classmethod
    def from_dict(cls, data: dict) -> 'ReliableTask':
        """Create task from dictionary."""
        data = data.copy()
        data['status'] = TaskStatus(data['status'])
        return cls(**data)

class ReliableQueue:
    """Reliable task queue using Redis for persistence."""

    def __init__(self, queue_name: str = "reliable_crawl_queue"):
        """
        Initialize reliable queue.

        Args:
            queue_name: Name of the queue
        """
        self.queue_name = queue_name
        self.redis_client: Optional[redis.Redis] = None
        self._task_processors: Dict[str, callable] = {}

        # Redis keys
        self.pending_key = f"{queue_name}:pending"
        self.processing_key = f"{queue_name}:processing"
        self.completed_key = f"{queue_name}:completed"
        self.failed_key = f"{queue_name}:failed"
        self.dead_letter_key = f"{queue_name}:dead_letter"
        self.task_data_key = f"{queue_name}:tasks"

    async def initialize(self):
        """Initialize Redis connection."""
        if self.redis_client:
            return

        self.redis_client = redis.Redis(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            password=os.getenv("REDIS_PASSWORD", None),
            db=int(os.getenv("REDIS_DB", "0")),
            decode_responses=True
        )

        # Test connection
        await self.redis_client.ping()
        logger.info(f"Reliable queue initialized: {self.queue_name}")

    def register_processor(self, task_name: str, processor: callable):
        """Register a task processor function."""
        self._task_processors[task_name] = processor
        logger.info(f"Registered processor for task: {task_name}")

    async def enqueue(self, task: ReliableTask) -> str:
        """
        Enqueue a task for processing.

        Args:
            task: Task to enqueue

        Returns:
            Task ID
        """
        if not self.redis_client:
            await self.initialize()

        # Store task data
        await self.redis_client.hset(
            self.task_data_key,
            task.task_id,
            json.dumps(task.to_dict())
        )

        # Add to pending queue (sorted by priority)
        await self.redis_client.zadd(
            self.pending_key,
            {task.task_id: task.priority}
        )

        logger.info(f"Enqueued task {task.task_id} ({task.task_name}) with priority {task.priority}")
        return task.task_id

    async def dequeue(self, worker_id: str, timeout: int = 60) -> Optional[ReliableTask]:
        """
        Dequeue the highest priority task for processing.

        Args:
            worker_id: ID of the worker requesting the task
            timeout: Timeout in seconds

        Returns:
            Task to process or None if no tasks available
        """
        if not self.redis_client:
            await self.initialize()

        # Use BZPOPMAX for blocking pop with priority
        result = await self.redis_client.bzpopmax(self.pending_key, timeout=timeout)

        if not result:
            return None

        queue_name, task_id, priority = result

        # Get task data
        task_data = await self.redis_client.hget(self.task_data_key, task_id)
        if not task_data:
            logger.error(f"Task data not found for {task_id}")
            return None

        task = ReliableTask.from_dict(json.loads(task_data))

        # Mark as processing
        task.status = TaskStatus.PROCESSING
        task.started_at = time.time()
        task.worker_id = worker_id

        # Move to processing queue
        await self.redis_client.zadd(
            self.processing_key,
            {task_id: time.time()}
        )

        # Update task data
        await self.redis_client.hset(
            self.task_data_key,
            task_id,
            json.dumps(task.to_dict())
        )

        logger.info(f"Dequeued task {task_id} for worker {worker_id}")
        return task

    async def complete_task(self, task_id: str, result: Any = None):
        """Mark a task as completed."""
        if not self.redis_client:
            await self.initialize()

        # Get task data
        task_data = await self.redis_client.hget(self.task_data_key, task_id)
        if not task_data:
            logger.error(f"Task data not found for {task_id}")
            return

        task = ReliableTask.from_dict(json.loads(task_data))

        # Update task status
        task.status = TaskStatus.COMPLETED
        task.completed_at = time.time()

        # Remove from processing, add to completed
        await self.redis_client.zrem(self.processing_key, task_id)
        await self.redis_client.zadd(
            self.completed_key,
            {task_id: task.completed_at}
        )

        # Update task data
        await self.redis_client.hset(
            self.task_data_key,
            task_id,
            json.dumps(task.to_dict())
        )

        logger.info(f"Completed task {task_id}")

    async def fail_task(self, task_id: str, error: str):
        """Mark a task as failed and handle retries."""
        if not self.redis_client:
            await self.initialize()

        # Get task data
        task_data = await self.redis_client.hget(self.task_data_key, task_id)
        if not task_data:
            logger.error(f"Task data not found for {task_id}")
            return

        task = ReliableTask.from_dict(json.loads(task_data))

        # Update task
        task.error = error
        task.retry_count += 1

        # Remove from processing
        await self.redis_client.zrem(self.processing_key, task_id)

        if task.retry_count <= task.max_retries:
            # Retry: back to pending queue with lower priority
            task.status = TaskStatus.PENDING
            task.started_at = None
            task.worker_id = None

            # Reduce priority slightly for retry
            retry_priority = max(0, task.priority - task.retry_count)

            await self.redis_client.zadd(
                self.pending_key,
                {task_id: retry_priority}
            )

            logger.warning(f"Retrying task {task_id} (attempt {task.retry_count}/{task.max_retries})")

        else:
            # Dead letter: too many failures
            task.status = TaskStatus.DEAD_LETTER

            await self.redis_client.zadd(
                self.dead_letter_key,
                {task_id: time.time()}
            )

            logger.error(f"Task {task_id} moved to dead letter queue after {task.retry_count} failures")

        # Update task data
        await self.redis_client.hset(
            self.task_data_key,
            task_id,
            json.dumps(task.to_dict())
        )

    async def process_tasks(self, worker_id: str):
        """Main processing loop for a worker."""
        logger.info(f"Starting task processor for worker {worker_id}")

        while True:
            try:
                # Dequeue next task
                task = await self.dequeue(worker_id, timeout=30)

                if not task:
                    continue  # Timeout, continue polling

                # Process the task
                await self._process_single_task(task)

            except Exception as e:
                logger.error(f"Error in task processing loop: {e}")
                await asyncio.sleep(5)  # Brief pause before retrying

    async def _process_single_task(self, task: ReliableTask):
        """Process a single task."""
        try:
            logger.info(f"Processing task {task.task_id} ({task.task_name})")

            # Get processor function
            processor = self._task_processors.get(task.task_name)
            if not processor:
                raise ValueError(f"No processor registered for task: {task.task_name}")

            # Execute the task
            if asyncio.iscoroutinefunction(processor):
                result = await processor(*task.args, **task.kwargs)
            else:
                result = processor(*task.args, **task.kwargs)

            # Mark as completed
            await self.complete_task(task.task_id, result)

        except Exception as e:
            logger.error(f"Task {task.task_id} failed: {e}")
            await self.fail_task(task.task_id, str(e))

    async def cleanup_old_tasks(self, max_age_hours: int = 24):
        """Clean up old completed and failed tasks."""
        if not self.redis_client:
            await self.initialize()

        cutoff_time = time.time() - (max_age_hours * 3600)

        # Clean completed tasks
        old_completed = await self.redis_client.zrangebyscore(
            self.completed_key, 0, cutoff_time
        )

        if old_completed:
            await self.redis_client.zremrangebyscore(self.completed_key, 0, cutoff_time)
            await self.redis_client.hdel(self.task_data_key, *old_completed)
            logger.info(f"Cleaned up {len(old_completed)} old completed tasks")

        # Clean failed tasks (but keep dead letter)
        old_failed = await self.redis_client.zrangebyscore(
            self.failed_key, 0, cutoff_time
        )

        if old_failed:
            await self.redis_client.zremrangebyscore(self.failed_key, 0, cutoff_time)
            logger.info(f"Cleaned up {len(old_failed)} old failed tasks")

    async def get_queue_stats(self) -> Dict[str, int]:
        """Get queue statistics."""
        if not self.redis_client:
            await self.initialize()

        stats = {
            'pending': await self.redis_client.zcard(self.pending_key),
            'processing': await self.redis_client.zcard(self.processing_key),
            'completed': await self.redis_client.zcard(self.completed_key),
            'failed': await self.redis_client.zcard(self.failed_key),
            'dead_letter': await self.redis_client.zcard(self.dead_letter_key),
            'total_tasks': await self.redis_client.hlen(self.task_data_key)
        }

        return stats

    async def recover_stale_tasks(self, max_processing_time: int = 3600):
        """Recover tasks that have been processing too long."""
        if not self.redis_client:
            await self.initialize()

        cutoff_time = time.time() - max_processing_time

        # Find stale processing tasks
        stale_tasks = await self.redis_client.zrangebyscore(
            self.processing_key, 0, cutoff_time
        )

        for task_id in stale_tasks:
            logger.warning(f"Recovering stale task: {task_id}")
            await self.fail_task(task_id, "Task processing timeout - recovered")

        if stale_tasks:
            logger.info(f"Recovered {len(stale_tasks)} stale tasks")

# Global reliable queue instance
_reliable_queue: Optional[ReliableQueue] = None

async def get_reliable_queue() -> ReliableQueue:
    """Get or create the global reliable queue."""
    global _reliable_queue
    if _reliable_queue is None:
        _reliable_queue = ReliableQueue()
        await _reliable_queue.initialize()
    return _reliable_queue