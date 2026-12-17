"""Simple scheduler for periodic tasks using FastQueue."""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Callable
from services.fastqueue_service import get_fastqueue_service

logger = logging.getLogger(__name__)

class TaskScheduler:
    """Simple scheduler for periodic tasks."""

    def __init__(self):
        self.running = False
        self.tasks: List[Dict] = []

    def add_task(self, task_name: str, interval_seconds: int, **kwargs):
        """Add a periodic task to the scheduler."""
        self.tasks.append({
            'task_name': task_name,
            'interval': interval_seconds,
            'last_run': None,
            'kwargs': kwargs
        })
        logger.info(f"Added scheduled task: {task_name} (every {interval_seconds}s)")

    async def start(self):
        """Start the scheduler."""
        logger.info("Starting task scheduler")
        self.running = True

        while self.running:
            current_time = datetime.utcnow()

            for task in self.tasks:
                # Check if it's time to run this task
                if (task['last_run'] is None or
                    (current_time - task['last_run']).total_seconds() >= task['interval']):

                    try:
                        logger.info(f"Executing scheduled task: {task['task_name']}")
                        fastqueue_service = await get_fastqueue_service()
                        await fastqueue_service.submit_task(
                            task['task_name'],
                            **task['kwargs']
                        )
                        task['last_run'] = current_time
                        logger.info(f"Successfully scheduled task: {task['task_name']}")

                    except Exception as e:
                        logger.error(f"Error scheduling task {task['task_name']}: {e}")

            # Sleep for a short interval before checking again
            await asyncio.sleep(10)  # Check every 10 seconds

    def stop(self):
        """Stop the scheduler."""
        logger.info("Stopping task scheduler")
        self.running = False

async def main():
    """Main scheduler process."""
    logger.info("Starting CartIQ scheduler")

    # Import tasks to ensure they're registered
    import tasks

    scheduler = TaskScheduler()

    # Add periodic tasks
    scheduler.add_task('scan_urls_for_crawl', 60)  # Every minute
    scheduler.add_task('cleanup_old_logs', 21600)  # Every 6 hours

    try:
        await scheduler.start()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt, shutting down scheduler...")
    finally:
        scheduler.stop()

if __name__ == "__main__":
    from logging_config import configure_logging

    configure_logging()
    asyncio.run(main())