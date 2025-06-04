from arq import create_pool
from arq.connections import RedisSettings
from arq.cron import cron
import os
from dotenv import load_dotenv
import logging
from worker.functions.scanner import scan_urls_for_crawl
from worker.functions.crawler import crawl_url
from worker.functions.parser import parse_url
from worker.functions.cleanup import cleanup_old_logs
from services.sync_domains import sync_domains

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
class WorkerSettings:
    redis_settings = REDIS_SETTINGS
    functions = [
        scan_urls_for_crawl,
        crawl_url,
        parse_url,
        cleanup_old_logs
    ]
    queue_name = 'crawl_queue'
    job_timeout = 300  # 5 minutes
    max_jobs = int(os.getenv("WORKER_CONCURRENCY", "4"))
    allow_abort_jobs = True
    
    def at_every_x_minutes(x: int, start: int = 0, end: int = 59):
        return {*list(range(start, end, x))}
    
    # Add cron jobs
    cron_jobs = [
        cron(scan_urls_for_crawl, minute=at_every_x_minutes(1)),  # Run every two minute, write a function for this
        cron(cleanup_old_logs, hour={6,12,18,24}),  # Run every 6 hours
    ]
    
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
