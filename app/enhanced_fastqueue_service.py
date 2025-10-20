"""Enhanced FastQueue service for CartIQ crawler with immediate ACK pattern."""
import asyncio
import logging
import uuid
from typing import Optional, Dict, Any, Callable
from fastqueue.clients.enhanced_client import EnhancedClient
from fastqueue.tasks.models import TaskPriority, TaskResult, TaskStatus
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class EnhancedFastQueueService:
    """Enhanced FastQueue service with immediate ACK and callback support."""

    def __init__(self, discovery_address: str = None):
        self.discovery_address = discovery_address or os.getenv("FASTQUEUE_DISCOVERY_ADDRESS", "tcp://127.0.0.1:5550")
        self.client: Optional[EnhancedClient] = None
        self._started = False
        self.pending_callbacks: Dict[str, Callable] = {}

    async def start(self):
        """Start the enhanced FastQueue client."""
        if self._started:
            return

        logger.info(f"Starting Enhanced FastQueue client with discovery address: {self.discovery_address}")
        self.client = EnhancedClient(discovery_address=self.discovery_address)
        await self.client.start()
        self._started = True
        logger.info("Enhanced FastQueue client started with immediate ACK support")

    async def stop(self):
        """Stop the enhanced FastQueue client."""
        if self.client and self._started:
            logger.info("Stopping Enhanced FastQueue client")
            self.client.stop()
            self._started = False

    async def submit_task(self,
                         task_name: str,
                         *args,
                         priority: TaskPriority = TaskPriority.NORMAL,
                         **kwargs) -> TaskResult:
        """Submit a task and get immediate ACK."""
        if not self._started:
            await self.start()

        logger.info(f"Submitting task {task_name} with priority {priority.value}")
        result = await self.client.delay(task_name, *args, priority=priority, **kwargs)

        # Log the immediate response
        if result.status == TaskStatus.ACCEPTED:
            logger.info(f"✅ Task {task_name} accepted: {result.result}")
        elif result.status == TaskStatus.REJECTED:
            logger.warning(f"❌ Task {task_name} rejected: {result.error}")
        else:
            logger.error(f"⚠️  Task {task_name} failed: {result.error}")

        return result

    async def submit_task_with_completion_callback(self,
                                                  task_name: str,
                                                  completion_callback: Callable,
                                                  *args,
                                                  priority: TaskPriority = TaskPriority.NORMAL,
                                                  **kwargs) -> TaskResult:
        """Submit a task with callback for completion notification."""
        if not self._started:
            await self.start()

        logger.info(f"Submitting task {task_name} with completion callback")
        result = await self.client.delay_with_callback(
            task_name, completion_callback, *args, priority=priority, **kwargs
        )

        return result

    async def submit_browser_task(self, url: str, **kwargs) -> TaskResult:
        """Submit a browser rendering task with high priority."""

        async def browser_completion_callback(callback_data):
            """Handle browser task completion."""
            task_id = callback_data['task_id']
            status = callback_data['status']

            if status == 'success':
                logger.info(f"🌐 Browser task {task_id} completed successfully for {url}")
                # Here you could update database, cache results, etc.
            else:
                error = callback_data.get('error', 'Unknown error')
                logger.error(f"🌐 Browser task {task_id} failed for {url}: {error}")

        return await self.submit_task_with_completion_callback(
            "crawl_url",  # Your existing crawl task
            browser_completion_callback,
            url,
            priority=TaskPriority.HIGH,  # Browser tasks get higher priority
            **kwargs
        )

    async def submit_crawl_batch(self, urls: list, max_concurrent: int = 5) -> Dict[str, TaskResult]:
        """Submit a batch of crawl tasks with controlled concurrency."""
        results = {}
        semaphore = asyncio.Semaphore(max_concurrent)

        async def submit_single_url(url: str):
            async with semaphore:
                return await self.submit_browser_task(url)

        # Submit all URLs concurrently but controlled
        tasks = [submit_single_url(url) for url in urls]
        task_results = await asyncio.gather(*tasks, return_exceptions=True)

        for url, result in zip(urls, task_results):
            if isinstance(result, Exception):
                logger.error(f"Failed to submit task for {url}: {result}")
                results[url] = None
            else:
                results[url] = result

        # Log summary
        accepted = sum(1 for r in results.values() if r and r.status == TaskStatus.ACCEPTED)
        rejected = sum(1 for r in results.values() if r and r.status == TaskStatus.REJECTED)
        failed = sum(1 for r in results.values() if r and r.status == TaskStatus.FAILURE)

        logger.info(f"📊 Batch submission results: {accepted} accepted, {rejected} rejected, {failed} failed")

        return results

    async def enqueue_job(self,
                         function_name: str,
                         _queue_name: str = None,  # Ignored, kept for compatibility
                         **kwargs) -> TaskResult:
        """Compatibility method that mimics ARQ's enqueue_job interface."""
        return await self.submit_task(function_name, **kwargs)

# Global instance
_enhanced_fastqueue_service: Optional[EnhancedFastQueueService] = None

async def get_enhanced_fastqueue_service() -> EnhancedFastQueueService:
    """Get or create the global enhanced FastQueue service instance."""
    global _enhanced_fastqueue_service
    if _enhanced_fastqueue_service is None:
        _enhanced_fastqueue_service = EnhancedFastQueueService()
        await _enhanced_fastqueue_service.start()
    return _enhanced_fastqueue_service

async def shutdown_enhanced_fastqueue_service():
    """Shutdown the global enhanced FastQueue service."""
    global _enhanced_fastqueue_service
    if _enhanced_fastqueue_service:
        await _enhanced_fastqueue_service.stop()
        _enhanced_fastqueue_service = None