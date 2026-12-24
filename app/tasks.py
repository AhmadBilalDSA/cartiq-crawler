"""Task definitions for FastQueue workers."""
import logging
import asyncio
from datetime import datetime, timedelta
from typing import Dict
import aiohttp
from utils.content import content_digest
from utils.safe_http import public_session
import zlib
import gzip
from sqlalchemy import select, and_, or_, func, text
from sqlalchemy.orm import selectinload
from urllib.parse import urlparse
import redis.asyncio as redis
import os
from dotenv import load_dotenv

from fastworker import task
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, CrawlStatus
from models.domain import Domain, DomainSettings
from services.rate_limiter import RateLimiter
from services.fastqueue_service import get_fastqueue_service

load_dotenv()

# Set up logging
logger = logging.getLogger(__name__)

# Redis connection for rate limiting
async def get_redis_connection():
    """Get Redis connection for rate limiting."""
    return redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.getenv("REDIS_PASSWORD", None),
        db=int(os.getenv("REDIS_DB", "0"))
    )

@task
async def scan_urls_for_crawl() -> Dict:
    """Producer function that scans URLs table for URLs that need to be crawled"""
    logger.info("Scanning URLs for crawl...")

    # Get Redis connection for rate limiting
    redis_conn = await get_redis_connection()

    async with AsyncSessionLocal() as session:
        # Get current time
        current_time = datetime.utcnow()

        # First, get all active domains
        domain_query = select(Domain).where(Domain.is_active == True)
        domain_result = await session.execute(domain_query)
        domains = domain_result.scalars().all()

        if not domains:
            logger.info("No active domains found")
            return {"status": "no_domains", "urls_queued": 0}

        logger.info(f"Found {len(domains)} active domains")

        # Initialize rate limiter
        rate_limiter = RateLimiter(redis_conn)

        # Get FastQueue service for task submission
        fastqueue_service = await get_fastqueue_service()

        # Store URLs for each domain that can be crawled
        domain_urls = {}
        total_urls = 0

        # Process each domain
        for domain in domains:
            # Get domain settings
            domain_settings = await session.execute(
                select(DomainSettings).where(DomainSettings.domain_id == domain.id)
            )
            settings = domain_settings.scalar_one_or_none()

            if not settings:
                logger.warning(f"No rate limit settings found for domain {domain.domain}, skipping")
                continue

            # Get current rate limit status
            throttle_info = await rate_limiter.get_throttle_guidance(domain.domain)

            if throttle_info["should_throttle"]:
                logger.info(f"Domain {domain.domain} is currently throttled, will process in next interval")
                continue

            # Calculate how many URLs we can queue based on rate limit
            rate_limit = throttle_info["rate_limit_value"]
            if rate_limit is None:
                rate_limit = 100  # Default rate limit if not set

            # For FastQueue, we'll use a simpler approach since there's no built-in queue length check
            available_slots = rate_limit // 10  # Conservative estimate

            # Get URLs for this domain that need crawling
            url_query = select(URL).where(
                and_(
                    URL.domain_id == domain.id,
                    URL.is_active == True,
                    URL.url_frequency != 0,
                    or_(
                        URL.last_crawl_status != CrawlStatus.PROCESSING,
                        URL.last_crawl_status == None
                    ),
                    or_(
                        URL.last_crawl_at == None,
                        func.extract('epoch', func.now() - URL.last_crawl_at) >= URL.url_frequency
                    )
                )
            ).order_by(URL.last_crawl_at.asc().nulls_first()).limit(available_slots)

            url_result = await session.execute(url_query)
            urls = url_result.scalars().all()

            if urls:
                # Store URLs for this domain
                domain_urls[domain.domain] = {
                    'urls': urls,
                    'available_slots': available_slots
                }
                total_urls += len(urls)

        if not domain_urls:
            logger.info("No URLs found that need crawling")
            return {"status": "no_urls", "urls_queued": 0}

        logger.info(f"Found {total_urls} URLs across {len(domain_urls)} domains that need crawling")

        # Submit URLs to FastQueue
        urls_queued = 0
        for domain_name, domain_data in domain_urls.items():
            for url in domain_data['urls']:
                try:
                    await fastqueue_service.submit_task(
                        'crawl_url',
                        url_id=url.id,
                        url=url.url
                    )
                    logger.info(f"Queued URL {url.url} for domain {domain_name}")
                    urls_queued += 1
                except Exception as e:
                    logger.error(f"Error queueing URL {url.url}: {e}")

    await redis_conn.aclose()
    return {"status": "success", "urls_queued": urls_queued}


@task
async def crawl_url(url_id: int, url: str) -> Dict:
    """Worker function that crawls a URL and creates a CrawlLog entry"""
    logger.info(f"Starting crawl for URL ID {url_id}: {url}")

    # Get Redis connection for rate limiting
    redis_conn = await get_redis_connection()

    # Check if domain is active
    async with AsyncSessionLocal() as db:
        logger.debug(f"Loading URL {url_id} with domain relationship")
        # Load URL with domain relationship
        stmt = select(URL).options(selectinload(URL.domain)).where(URL.id == url_id)
        result = await db.execute(stmt)
        url_obj = result.scalar_one_or_none()

        if not url_obj:
            logger.error(f"URL object not found for ID {url_id}")
            await redis_conn.aclose()
            return {
                "status": "error",
                "error": "URL not found"
            }

        if not url_obj.domain:
            logger.error(f"No domain associated with URL {url_id}: {url}")
            await redis_conn.aclose()
            return {
                "status": "error",
                "error": "No domain associated with URL"
            }

        if not url_obj.domain.is_active:
            logger.warning(f"Domain {url_obj.domain.domain} is not active for URL: {url}")
            await redis_conn.aclose()
            return {
                "status": "error",
                "error": "Domain is not active"
            }

        # check if already processing
        if url_obj.last_crawl_status == CrawlStatus.PROCESSING:
            logger.info(f"URL {url} is already being processed (last crawl at: {url_obj.last_crawl_at})")
            await redis_conn.aclose()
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
    rate_limiter = RateLimiter(redis_conn)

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
        await redis_conn.aclose()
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
                        await redis_conn.aclose()
                        return None
                else:
                    content = content.decode('utf-8')
                    logger.debug(f"Decoded content length: {len(content)} bytes")

                # Check if JavaScript rendering is needed and apply if necessary
                logger.info(f"Checking if JavaScript rendering is needed for {url}")
                try:
                    from services.javascript_renderer import render_if_needed
                    enhanced_content = await render_if_needed(url, content)
                    if enhanced_content != content:
                        logger.info(f"JavaScript rendering applied - content length: {len(content)} -> {len(enhanced_content)}")
                        content = enhanced_content
                    else:
                        logger.info("JavaScript rendering not needed or didn't improve content")
                except Exception as e:
                    logger.warning(f"JavaScript rendering failed for {url}, using static content: {e}")
                    # Continue with static content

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
                        fastqueue_service = await get_fastqueue_service()
                        await fastqueue_service.submit_task(
                            'parse_url',
                            url_id=url_id,
                            crawl_log_id=crawl_log.id
                        )

                    await redis_conn.aclose()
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

            await redis_conn.aclose()
            return {
                "status": "error",
                "error": str(e)
            }


@task
async def parse_url(url_id: int, crawl_log_id: int) -> Dict:
    """Worker function that parses crawled content using LLM"""
    logger.info(f"Starting parse for URL ID {url_id}, crawl log ID {crawl_log_id}")

    try:
        # Import here to avoid circular imports
        from services.page_analysis_service import PageAnalysisService

        async with AsyncSessionLocal() as db:
            # Get the crawl log
            crawl_log = await db.get(CrawlLog, crawl_log_id)
            if not crawl_log:
                logger.error(f"Crawl log {crawl_log_id} not found")
                return {
                    "status": "error",
                    "error": "Crawl log not found"
                }

            # Get the URL
            url_obj = await db.get(URL, url_id)
            if not url_obj:
                logger.error(f"URL {url_id} not found")
                return {
                    "status": "error",
                    "error": "URL not found"
                }

            # Parse content using LLM
            page_analysis = PageAnalysisService()

            # Decompress content
            if crawl_log.compressed_content:
                content = zlib.decompress(crawl_log.compressed_content).decode('utf-8')
            else:
                logger.warning(f"No content found for crawl log {crawl_log_id}")
                return {
                    "status": "error",
                    "error": "No content to parse"
                }

            # Analyze page
            result = await page_analysis.analyze_page(
                url=url_obj.url,
                html_content=content,
                url_id=url_id,
                crawl_log_id=crawl_log_id
            )

            logger.info(f"Successfully parsed URL {url_id}")
            return {
                "status": "success",
                "parse_result": result
            }

    except Exception as e:
        logger.error(f"Error parsing URL {url_id}: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e)
        }


@task
async def cleanup_old_logs() -> Dict:
    """Cleanup old logs and maintain database hygiene"""
    logger.info("Starting cleanup of old logs")

    try:
        async with AsyncSessionLocal() as db:
            # Define cleanup timeframes
            cutoff_date = datetime.utcnow() - timedelta(days=30)

            # Clean up old crawl logs (keep only last 1000 per URL)
            cleanup_query = """
            DELETE FROM crawl_logs
            WHERE created_at < :cutoff_date
            AND id NOT IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (PARTITION BY url_id ORDER BY created_at DESC) as rn
                    FROM crawl_logs
                ) ranked WHERE rn <= 1000
            )
            """

            result = await db.execute(text(cleanup_query), {"cutoff_date": cutoff_date})
            deleted_count = result.rowcount
            await db.commit()

            logger.info(f"Cleaned up {deleted_count} old crawl logs")

            return {
                "status": "success",
                "deleted_logs": deleted_count
            }

    except Exception as e:
        logger.error(f"Error during cleanup: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e)
        }