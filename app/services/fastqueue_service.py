"""FastQueue service adapter for CartIQ crawler."""
import asyncio
import logging
from typing import Optional, Dict, Any
from fastworker import Client
from fastworker.tasks.models import TaskPriority, TaskResult, TaskStatus
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class FastQueueService:
    """Service class to manage FastQueue client for job submission."""

    def __init__(self, discovery_address: str = None):
        self.discovery_address = discovery_address or os.getenv("FASTWORKER_DISCOVERY_ADDRESS") or os.getenv("FASTQUEUE_DISCOVERY_ADDRESS", "tcp://127.0.0.1:5550")
        self.client: Optional[Client] = None
        self._started = False

    async def start(self):
        """Start the FastQueue client."""
        if self._started:
            return

        logger.info(f"Starting FastQueue client with discovery address: {self.discovery_address}")
        self.client = Client(discovery_address=self.discovery_address)
        await self.client.start()
        self._started = True
        logger.info("FastWorker client started")

    async def stop(self):
        """Stop the FastQueue client."""
        if self.client and self._started:
            logger.info("Stopping FastQueue client")
            self.client.stop()
            self._started = False

    async def submit_task(self,
                         task_name: str,
                         *args,
                         priority: TaskPriority = TaskPriority.NORMAL,
                         **kwargs) -> TaskResult:
        """Submit a task to FastQueue workers and get immediate ACK."""
        if not self._started:
            await self.start()

        logger.info(f"Submitting task {task_name} with priority {priority.value}")
        task_id = await self.client.delay(task_name, *args, priority=priority, **kwargs)
        # fastworker submits in the background and returns the task id at once;
        # the PENDING result it records is what callers report back.
        result = self.client.get_result(task_id)
        logger.info(f"Task {task_name} submitted as {task_id}")

        return result

    async def enqueue_job(self,
                         function_name: str,
                         _queue_name: str = None,  # Ignored in fastqueue, kept for compatibility
                         **kwargs) -> TaskResult:
        """
        Compatibility method that mimics ARQ's enqueue_job interface.
        Maps to FastQueue's submit_task method.
        """
        return await self.submit_task(function_name, **kwargs)

# Global instance
_fastqueue_service: Optional[FastQueueService] = None

async def get_fastqueue_service() -> FastQueueService:
    """Get or create the global FastQueue service instance."""
    global _fastqueue_service
    if _fastqueue_service is None:
        _fastqueue_service = FastQueueService()
        await _fastqueue_service.start()
    return _fastqueue_service

async def shutdown_fastqueue_service():
    """Shutdown the global FastQueue service."""
    global _fastqueue_service
    if _fastqueue_service:
        await _fastqueue_service.stop()
        _fastqueue_service = None