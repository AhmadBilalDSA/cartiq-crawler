from arq import create_pool
from arq.connections import RedisSettings
import os
from dotenv import load_dotenv
import logging
from typing import Dict, Optional
from datetime import datetime, timedelta
from services.sitemap_crawl import SitemapCrawler
from services.page_analysis import PageAnalyzer
from services.page_crawl import PageCrawler
import json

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

# Domain-specific rate limiting
DOMAIN_RATE_LIMITS = {}

async def get_domain_rate_limit(ctx, domain: str) -> Dict:
    """Get or create rate limit for a domain"""
    if domain not in DOMAIN_RATE_LIMITS:
        DOMAIN_RATE_LIMITS[domain] = {
            'last_request': datetime.now(),
            'request_count': 0,
            'max_requests': 5,  # requests per second
            'delay': 1.0  # seconds between requests
        }
    return DOMAIN_RATE_LIMITS[domain]

async def process_sitemap_crawl(ctx, domain: str) -> Dict:
    """Process sitemap crawl for a domain"""
    logger.info(f"Starting sitemap crawl for domain: {domain}")
    
    # Get rate limit for domain
    rate_limit = await get_domain_rate_limit(ctx, domain)
    
    # Initialize crawler with domain-specific rate limits
    crawler = SitemapCrawler(
        domain=domain,
        max_concurrent_requests=rate_limit['max_requests'],
        request_delay=rate_limit['delay']
    )
    
    try:
        await crawler.crawl()
        return {'status': 'success', 'message': 'Sitemap crawl completed'}
    except Exception as e:
        logger.error(f"Error in sitemap crawl for {domain}: {e}")
        return {'status': 'error', 'message': str(e)}

async def process_page_analysis(ctx, domain: str) -> Dict:
    """Process page analysis for a domain"""
    logger.info(f"Starting page analysis for domain: {domain}")
    
    # Get rate limit for domain
    rate_limit = await get_domain_rate_limit(ctx, domain)
    
    # Initialize analyzer with domain-specific rate limits
    analyzer = PageAnalyzer(
        domain=domain,
        max_concurrent_requests=rate_limit['max_requests'],
        request_delay=rate_limit['delay']
    )
    
    try:
        url, analysis = await analyzer.find_product_page()
        if url and analysis:
            return {
                'status': 'success',
                'url': url,
                'analysis': analysis
            }
        return {'status': 'error', 'message': 'No suitable product page found'}
    except Exception as e:
        logger.error(f"Error in page analysis for {domain}: {e}")
        return {'status': 'error', 'message': str(e)}

async def process_page_crawl(ctx, domain: str, batch_size: int = 10) -> Dict:
    """Process page crawl for a domain"""
    logger.info(f"Starting page crawl for domain: {domain}")
    
    # Get rate limit for domain
    rate_limit = await get_domain_rate_limit(ctx, domain)
    
    # Initialize crawler with domain-specific rate limits
    crawler = PageCrawler(
        domain=domain,
        max_concurrent_requests=rate_limit['max_requests'],
        request_delay=rate_limit['delay']
    )
    
    try:
        await crawler.crawl_batch(batch_size=batch_size)
        return {'status': 'success', 'message': f'Processed batch of {batch_size} pages'}
    except Exception as e:
        logger.error(f"Error in page crawl for {domain}: {e}")
        return {'status': 'error', 'message': str(e)}

class WorkerSettings:
    redis_settings = REDIS_SETTINGS
    functions = [
        process_sitemap_crawl,
        process_page_analysis,
        process_page_crawl
    ]
    queue_name = 'crawl_queue'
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
