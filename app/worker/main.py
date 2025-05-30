from arq import create_pool
from arq.connections import RedisSettings
import os
from dotenv import load_dotenv
import logging
from typing import Dict, Optional, List
from datetime import datetime, timedelta
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from database import async_session
from models.crawl import URL, CrawlLog, ParserLog, CrawlStatus
import aiohttp
import json
import zlib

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

async def scan_urls_for_crawl(ctx) -> None:
    """Producer function that scans URLs table for URLs that need to be crawled"""
    logger.info("Scanning URLs for crawl...")
    
    async with async_session() as session:
        # Get current time
        current_time = datetime.utcnow()
        
        # Build query to find URLs that need crawling
        query = select(URL).where(
            and_(
                URL.is_active == True,
                URL.url_frequency != 0,
                or_(
                    URL.last_crawl_at == None,
                    current_time - URL.last_crawl_at >= timedelta(seconds=URL.url_frequency)
                )
            )
        ).order_by(URL.last_crawl_at.asc().nulls_first())
        
        # Execute query
        result = await session.execute(query)
        urls = result.scalars().all()
        
        if not urls:
            logger.info("No URLs found that need crawling")
            return
            
        logger.info(f"Found {len(urls)} URLs that need crawling")
        
        # Queue each URL for crawling
        for url in urls:
            await ctx['redis'].enqueue_job(
                'crawl_url',
                url_id=url.id,
                url=url.url,
                _queue_name='crawl_queue'
            )
            logger.info(f"Queued URL {url.url} for crawling")

async def crawl_url(ctx, url_id: int, url: str) -> Dict:
    """Worker function that crawls a URL and creates a CrawlLog entry"""
    logger.info(f"Crawling URL: {url}")
    
    # Create aiohttp session
    async with aiohttp.ClientSession() as session:
        try:
            # Fetch the page
            async with session.get(url) as response:
                content = await response.text()
                status = response.status
                
                # Create crawl log entry
                async with async_session() as db:
                    crawl_log = CrawlLog(
                        url_id=url_id,
                        status=CrawlStatus.DONE,
                        http_status=status,
                        content_hash=hash(content),
                        compressed_content=zlib.compress(content.encode()) if status == 200 else None
                    )
                    db.add(crawl_log)
                    
                    # Update URL's last crawl info
                    url_obj = await db.get(URL, url_id)
                    url_obj.last_crawl_at = datetime.utcnow()
                    url_obj.last_crawl_log_id = crawl_log.id
                    url_obj.last_crawl_status = CrawlStatus.DONE
                    
                    await db.commit()
                    
                    # If successful, queue for parsing
                    if status == 200:
                        await ctx['redis'].enqueue_job(
                            'parse_url',
                            url_id=url_id,
                            crawl_log_id=crawl_log.id,
                            _queue_name='parse_queue'
                        )
                    
                    return {
                        "status": "success",
                        "http_status": status,
                        "crawl_log_id": crawl_log.id
                    }
                    
        except Exception as e:
            logger.error(f"Error crawling URL {url}: {str(e)}")
            
            # Log the failure
            async with async_session() as db:
                crawl_log = CrawlLog(
                    url_id=url_id,
                    status=CrawlStatus.FAILED,
                    http_status=None
                )
                db.add(crawl_log)
                
                # Update URL's last crawl info
                url_obj = await db.get(URL, url_id)
                url_obj.last_crawl_at = datetime.utcnow()
                url_obj.last_crawl_log_id = crawl_log.id
                url_obj.last_crawl_status = CrawlStatus.FAILED
                
                await db.commit()
            
            return {
                "status": "error",
                "error": str(e)
            }

async def parse_url(ctx, url_id: int, crawl_log_id: int) -> Dict:
    """Worker function that parses a crawled URL's content"""
    logger.info(f"Parsing URL ID: {url_id}")
    
    async with async_session() as db:
        # Get URL and crawl log
        url_obj = await db.get(URL, url_id)
        crawl_log = await db.get(CrawlLog, crawl_log_id)
        
        if not url_obj or not crawl_log:
            return {"status": "error", "error": "URL or crawl log not found"}
            
        if not crawl_log.compressed_content:
            return {"status": "error", "error": "No content to parse"}
            
        try:
            # Decompress content
            content = zlib.decompress(crawl_log.compressed_content).decode()
            
            # Check content category
            if url_obj.content_category:
                # Create parser log
                parser_log = ParserLog(
                    url_id=url_id,
                    parser_type=url_obj.content_category,
                    parser_status="SUCCESS"
                )
                db.add(parser_log)
                
                # Update URL's last parser info
                url_obj.last_parser_log_id = parser_log.id
                
                # Execute premapped function if exists
                if hasattr(ctx, f'parse_{url_obj.content_category}'):
                    parser_func = getattr(ctx, f'parse_{url_obj.content_category}')
                    parser_output = await parser_func(content)
                    parser_log.parser_output = json.dumps(parser_output)
                
                await db.commit()
                return {
                    "status": "success",
                    "parser_log_id": parser_log.id
                }
            else:
                return {
                    "status": "skipped",
                    "reason": "No content category defined"
                }
                
        except Exception as e:
            logger.error(f"Error parsing URL {url_id}: {str(e)}")
            
            # Log the failure
            parser_log = ParserLog(
                url_id=url_id,
                parser_type=url_obj.content_category,
                parser_status="FAILED",
                parser_error_trace=str(e)
            )
            db.add(parser_log)
            url_obj.last_parser_log_id = parser_log.id
            await db.commit()
            
            return {
                "status": "error",
                "error": str(e)
            }

class WorkerSettings:
    redis_settings = REDIS_SETTINGS
    functions = [
        scan_urls_for_crawl,
        crawl_url,
        parse_url
    ]
    queue_name = 'crawl_queue'
    job_timeout = 300  # 5 minutes
    max_jobs = int(os.getenv("WORKER_CONCURRENCY", "4"))
    allow_abort_jobs = True
    
    # Add cron jobs
    cron_jobs = [
        {
            'name': 'scan_urls',
            'function': 'scan_urls_for_crawl',
            'cron': '* * * * *',  # Run every minute
            'timeout': 60,  # 1 minute timeout
            'queue_name': 'crawl_queue'
        }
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
