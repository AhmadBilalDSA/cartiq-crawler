"""FastQueue worker implementation for CartIQ crawler."""
import asyncio
import logging
import os
import signal
from dotenv import load_dotenv
from fastqueue import Worker

# Load environment variables
load_dotenv()

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

async def main():
    """Main worker process."""
    worker_id = os.getenv("WORKER_ID", "cartiq-worker-1")
    base_address = os.getenv("WORKER_BASE_ADDRESS", "tcp://127.0.0.1:5555")
    discovery_address = os.getenv("FASTQUEUE_DISCOVERY_ADDRESS", "tcp://127.0.0.1:5550")

    # Enhanced worker parameters for browser tasks
    max_queue_size = int(os.getenv("WORKER_MAX_QUEUE_SIZE", "20"))  # Larger queue for bursts
    max_concurrent_tasks = int(os.getenv("WORKER_MAX_CONCURRENT", "5"))  # More concurrent for mixed workload

    logger.info(f"Starting enhanced FastQueue worker: {worker_id}")
    logger.info(f"Base address: {base_address}")
    logger.info(f"Discovery address: {discovery_address}")
    logger.info(f"Max queue size: {max_queue_size}")
    logger.info(f"Max concurrent tasks: {max_concurrent_tasks}")

    # Import tasks to register them
    import tasks  # This will register all @task decorated functions

    # Create and start enhanced worker
    worker = Worker(
        worker_id=worker_id,
        base_address=base_address,
        discovery_address=discovery_address,
        max_queue_size=max_queue_size,
        max_concurrent_tasks=max_concurrent_tasks
    )

    try:
        await worker.start()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt, shutting down...")
    except Exception as e:
        logger.error(f"Worker error: {e}", exc_info=True)
    finally:
        worker.stop()

if __name__ == "__main__":
    asyncio.run(main())