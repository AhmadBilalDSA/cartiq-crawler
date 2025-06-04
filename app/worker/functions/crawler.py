import logging
from typing import Dict
import aiohttp
import zlib
from datetime import datetime
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, CrawlStatus
from models.domain import Domain
from urllib.parse import urlparse
from services.rate_limiter import RateLimiter
import asyncio
import gzip
from sqlalchemy import select
from sqlalchemy.orm import selectinload

# Set up logging
logger = logging.getLogger(__name__)

async def crawl_url(ctx, url_id: int, url: str) -> Dict:
    """Worker function that crawls a URL and creates a CrawlLog entry"""
    logger.info(f"Crawling URL: {url}")
    
    # Check if domain is active
    async with AsyncSessionLocal() as db:
        # Load URL with domain relationship
        stmt = select(URL).options(selectinload(URL.domain)).where(URL.id == url_id)
        result = await db.execute(stmt)
        url_obj = result.scalar_one_or_none()
        
        if not url_obj or not url_obj.domain or not url_obj.domain.is_active:
            logger.warning(f"Domain is not active for URL: {url}")
            return {
                "status": "error",
                "error": "Domain is not active"
            }
        # check if already processing
        if url_obj.last_crawl_status == CrawlStatus.PROCESSING:
            logger.info(f"URL {url} is already being processed")
            return {
                "status": "error",
                "error": "URL is already being processed"
            }
        # Update last_crawl_at at the start of the crawl
        url_obj.last_crawl_at = datetime.utcnow()
        url_obj.last_crawl_status = CrawlStatus.PROCESSING
        await db.commit()
    
    # Initialize rate limiter
    rate_limiter = RateLimiter(ctx['redis'])
    
    # Extract domain from URL
    domain = urlparse(url).netloc
    
    # Get throttle guidance
    throttle_info = await rate_limiter.get_throttle_guidance(domain)
    if throttle_info["should_throttle"]:
        delay = throttle_info["delay_seconds"]
        logger.info(f"Rate limit approaching for domain {domain}. Waiting {delay:.2f} seconds")
        await asyncio.sleep(delay)
    
    # Check rate limit
    if await rate_limiter.is_rate_limited(domain):
        logger.warning(f"Rate limit exceeded for domain: {domain}")
        # Update last_crawl_status to FAILED
        url_obj.last_crawl_status = CrawlStatus.RATE_LIMIT_EXCEEDED
        await db.commit()
        return {
            "status": "error",
            "error": "Rate limit exceeded"
        }
    
    # Create aiohttp session
    async with aiohttp.ClientSession() as session:
        try:
            # Fetch the page
            async with session.get(url) as response:
                
                content = await response.read()
                status = response.status
                crawl_status = CrawlStatus.DONE
                future_is_active = True
                if status == 404:
                    crawl_status = CrawlStatus.NOT_FOUND
                    future_is_active = False
                
                content_type = response.headers.get('content-type', '').lower()
                is_gzipped = (
                    'gzip' in content_type or 
                    'application/gzip' in content_type or 
                    (url.endswith('.gz') and content.startswith(b'\x1f\x8b'))  # Check gzip magic number
                )
                            
                if is_gzipped:
                    logger.info(f"Decompressing gzipped content from {url}")
                    try:
                        content = gzip.decompress(content)
                    except Exception as e:
                        logger.error(f"Error decompressing gzipped content from {url}: {e}")
                        return None
                else:
                    content = content.decode('utf-8')

                # Create crawl log entry
                async with AsyncSessionLocal() as db:

                    crawl_log = CrawlLog(
                        url_id=url_id,
                        status=crawl_status,
                        http_status=status,
                        content_hash=hash(content),
                        compressed_content=zlib.compress(content.encode()) if status == 200 else None
                    )
                    db.add(crawl_log)
                    
                    # Update URL's last crawl info
                    url_obj = await db.get(URL, url_id)
                    url_obj.last_crawl_log_id = crawl_log.id
                    url_obj.last_crawl_status = crawl_status
                    url_obj.is_active = future_is_active
                    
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
            async with AsyncSessionLocal() as db:
                crawl_log = CrawlLog(
                    url_id=url_id,
                    status=CrawlStatus.FAILED,
                    http_status=None
                )
                db.add(crawl_log)
                
                # Update URL's last crawl info
                url_obj = await db.get(URL, url_id)
                url_obj.last_crawl_log_id = crawl_log.id
                url_obj.last_crawl_status = CrawlStatus.FAILED
                
                await db.commit()
            
            return {
                "status": "error",
                "error": str(e)
            } 