import logging
from typing import Dict
import aiohttp
from utils.content import content_digest
from utils.safe_http import public_session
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
    logger.info(f"Starting crawl for URL ID {url_id}: {url}")
    
    # Check if domain is active
    async with AsyncSessionLocal() as db:
        logger.debug(f"Loading URL {url_id} with domain relationship")
        # Load URL with domain relationship
        stmt = select(URL).options(selectinload(URL.domain)).where(URL.id == url_id)
        result = await db.execute(stmt)
        url_obj = result.scalar_one_or_none()
        
        if not url_obj:
            logger.error(f"URL object not found for ID {url_id}")
            return {
                "status": "error",
                "error": "URL not found"
            }
            
        if not url_obj.domain:
            logger.error(f"No domain associated with URL {url_id}: {url}")
            return {
                "status": "error",
                "error": "No domain associated with URL"
            }
            
        if not url_obj.domain.is_active:
            logger.warning(f"Domain {url_obj.domain.domain} is not active for URL: {url}")
            return {
                "status": "error",
                "error": "Domain is not active"
            }
            
        # check if already processing
        if url_obj.last_crawl_status == CrawlStatus.PROCESSING:
            logger.info(f"URL {url} is already being processed (last crawl at: {url_obj.last_crawl_at})")
            return {
                "status": "error",
                "error": "URL is already being processed"
            }
            
        # Fetch the URL as stored, not as passed in the task arguments.
        url = url_obj.url

        logger.info(f"Updating URL {url_id} status to PROCESSING")
        # Update last_crawl_at at the start of the crawl
        url_obj.last_crawl_at = datetime.utcnow()
        url_obj.last_crawl_status = CrawlStatus.PROCESSING
        await db.commit()
    
    # Initialize rate limiter
    logger.debug("Initializing rate limiter")
    rate_limiter = RateLimiter(ctx['redis'])
    
    # Extract domain from URL
    domain = urlparse(url).netloc
    logger.debug(f"Extracted domain: {domain}")
    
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
        async with AsyncSessionLocal() as db:
            url_obj = await db.get(URL, url_id)
            url_obj.last_crawl_status = CrawlStatus.RATE_LIMIT_EXCEEDED
            await db.commit()
        return {
            "status": "error",
            "error": "Rate limit exceeded"
        }
    
    # Create aiohttp session
    logger.debug(f"Creating HTTP session for {url}")
    async with public_session() as session:
        try:
            # Fetch the page
            logger.info(f"Sending GET request to {url}")
            async with session.get(url) as response:
                logger.debug(f"Received response with status {response.status} from {url}")
                content = await response.read()
                status = response.status
                crawl_status = CrawlStatus.DONE
                future_is_active = True
                
                if status == 404:
                    logger.info(f"URL {url} returned 404 - marking as NOT_FOUND")
                    crawl_status = CrawlStatus.NOT_FOUND
                    future_is_active = False
                
                content_type = response.headers.get('content-type', '').lower()
                logger.debug(f"Content-Type: {content_type}")
                
                is_gzipped = (
                    'gzip' in content_type or 
                    'application/gzip' in content_type or 
                    (url.endswith('.gz') and content.startswith(b'\x1f\x8b'))  # Check gzip magic number
                )
                            
                if is_gzipped:
                    logger.info(f"Decompressing gzipped content from {url}")
                    try:
                        content = gzip.decompress(content)
                        logger.debug(f"Successfully decompressed content from {url}")
                    except Exception as e:
                        logger.error(f"Error decompressing gzipped content from {url}: {e}")
                        return None
                else:
                    content = content.decode('utf-8')
                    logger.debug(f"Decoded content length: {len(content)} bytes")

                # Create crawl log entry
                logger.info(f"Creating crawl log entry for URL {url_id}")
                async with AsyncSessionLocal() as db:
                    crawl_log = CrawlLog(
                        url_id=url_id,
                        status=crawl_status,
                        http_status=status,
                        content_hash=content_digest(content),
                        compressed_content=zlib.compress(content.encode()) if status == 200 else None
                    )
                    db.add(crawl_log)
                    await db.commit()  # Commit to get the ID
                    
                    # Update URL's last crawl info
                    url_obj = await db.get(URL, url_id)
                    url_obj.last_crawl_log_id = crawl_log.id
                    url_obj.last_crawl_status = crawl_status
                    url_obj.is_active = future_is_active
                    
                    await db.commit()
                    logger.info(f"Successfully created crawl log entry with ID {crawl_log.id}")
                    
                    # If successful, queue for parsing
                    if status == 200:
                        logger.info(f"Queueing URL {url_id} for parsing")
                        await ctx['redis'].enqueue_job(
                            'parse_url',
                            url_id=url_id,
                            crawl_log_id=crawl_log.id,
                            _queue_name='crawl_queue'
                        )
                    
                    return {
                        "status": "success",
                        "http_status": status,
                        "crawl_log_id": crawl_log.id
                    }
                    
        except Exception as e:
            logger.error(f"Error crawling URL {url}: {str(e)}", exc_info=True)
            
            # Log the failure
            logger.info(f"Creating failure crawl log entry for URL {url_id}")
            async with AsyncSessionLocal() as db:
                crawl_log = CrawlLog(
                    url_id=url_id,
                    status=CrawlStatus.FAILED,
                    http_status=None
                )
                db.add(crawl_log)
                await db.commit()  # Commit to get the ID
                
                # Update URL's last crawl info
                url_obj = await db.get(URL, url_id)
                url_obj.last_crawl_log_id = crawl_log.id
                url_obj.last_crawl_status = CrawlStatus.FAILED
                
                await db.commit()
                logger.info(f"Created failure crawl log entry with ID {crawl_log.id}")
            
            return {
                "status": "error",
                "error": str(e)
            } 