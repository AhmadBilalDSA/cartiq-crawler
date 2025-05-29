from arq import create_pool
from arq.connections import RedisSettings
import os
from dotenv import load_dotenv
import logging

from services.agent import Agent

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Redis settings from environment
REDIS_SETTINGS = RedisSettings(
    host=os.getenv("REDIS_HOST", "localhost"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    password=os.getenv("REDIS_PASSWORD", None),
    database=int(os.getenv("REDIS_DB", "0"))
)

async def process_query(ctx, query: str, preferences: str, task_id: str) -> dict:
    """Process a search query using the Agent class"""
    agent = Agent(content_type="product")
    return await agent.process_query(query, preferences, task_id)

class WorkerSettings:
    redis_settings = REDIS_SETTINGS
    functions = [process_query]
    queue_name = 'index_queue'
    job_timeout = 300  # 5 minutes
    max_jobs = int(os.getenv("WORKER_CONCURRENCY", "4"))
    allow_abort_jobs = True
    
    @staticmethod
    async def on_startup(ctx):
        """Initialize worker context"""
        logger.info("Starting worker initialization...")
        
        # Create Redis pool
        logger.info("Creating Redis pool...")
        ctx['redis'] = await create_pool(REDIS_SETTINGS)
        
        logger.info(f"Worker context initialized with keys: {list(ctx.keys())}")

    @staticmethod
    async def on_shutdown(ctx):
        """Cleanup worker context"""
        logger.info("Worker shutting down...")
        if 'redis' in ctx:
            await ctx['redis'].aclose()
            logger.info("Redis connection closed")
