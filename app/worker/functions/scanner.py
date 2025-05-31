import logging
from datetime import datetime, timedelta
from sqlalchemy import select, and_, or_
from database import AsyncSessionLocal
from models.crawl import URL
from models.domain import Domain

# Set up logging
logger = logging.getLogger(__name__)

async def scan_urls_for_crawl(ctx) -> None:
    """Producer function that scans URLs table for URLs that need to be crawled"""
    logger.info("Scanning URLs for crawl...")
    
    async with AsyncSessionLocal() as session:
        # Get current time
        current_time = datetime.utcnow()
        
        # Build query to find URLs that need crawling
        query = select(URL).join(Domain).where(
            and_(
                URL.is_active == True,
                Domain.is_active == True,  # Check domain is active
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