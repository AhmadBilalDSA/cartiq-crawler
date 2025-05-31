import logging
from sqlalchemy import select, and_, desc
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, ParserLog
import os

# Set up logging
logger = logging.getLogger(__name__)

async def cleanup_old_logs(ctx) -> None:
    """Cleanup function that maintains only the last N logs for each URL"""
    logger.info("Starting cleanup of old logs...")
    
    # Get max logs to keep from environment or use default
    max_logs = int(os.getenv("MAX_LOGS_PER_URL", "2"))
    
    async with AsyncSessionLocal() as session:
        # Get all URLs
        urls = await session.execute(select(URL))
        urls = urls.scalars().all()
        
        for url in urls:
            # Cleanup crawl logs
            crawl_logs = await session.execute(
                select(CrawlLog)
                .where(CrawlLog.url_id == url.id)
                .order_by(desc(CrawlLog.created_at))
            )
            crawl_logs = crawl_logs.scalars().all()
            
            # Keep only the last N logs
            if len(crawl_logs) > max_logs:
                for log in crawl_logs[max_logs:]:
                    await session.delete(log)
                logger.info(f"Deleted {len(crawl_logs) - max_logs} old crawl logs for URL {url.url}")
            
            # Cleanup parser logs
            parser_logs = await session.execute(
                select(ParserLog)
                .where(ParserLog.url_id == url.id)
                .order_by(desc(ParserLog.created_at))
            )
            parser_logs = parser_logs.scalars().all()
            
            # Keep only the last N logs
            if len(parser_logs) > max_logs:
                for log in parser_logs[max_logs:]:
                    await session.delete(log)
                logger.info(f"Deleted {len(parser_logs) - max_logs} old parser logs for URL {url.url}")
        
        await session.commit()
        logger.info("Cleanup of old logs completed") 