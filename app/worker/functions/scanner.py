import logging
from datetime import datetime, timedelta
from sqlalchemy import select, and_, or_, text, func
from database import AsyncSessionLocal
from models.crawl import URL, CrawlStatus
from models.domain import Domain, DomainSettings
from collections import defaultdict
from services.rate_limiter import RateLimiter
import random

# Set up logging
logger = logging.getLogger(__name__)

async def scan_urls_for_crawl(ctx) -> None:
    """Producer function that scans URLs table for URLs that need to be crawled"""
    logger.info("Scanning URLs for crawl...")
    
    async with AsyncSessionLocal() as session:
        # Get current time
        current_time = datetime.utcnow()
        
        # First, get all active domains
        domain_query = select(Domain).where(Domain.is_active == True)
        domain_result = await session.execute(domain_query)
        domains = domain_result.scalars().all()
        
        if not domains:
            logger.info("No active domains found")
            return
            
        logger.info(f"Found {len(domains)} active domains")
        
        # Initialize rate limiter
        rate_limiter = RateLimiter(ctx['redis'])
        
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
            
            # Get count of pending jobs for this domain
            pending_jobs = await ctx['redis'].llen(f"crawl_queue:{domain.domain}")
            
            # Calculate available slots
            available_slots = max(0, rate_limit - pending_jobs)
            
            if available_slots <= 0:
                logger.info(f"No available slots for domain {domain.domain}, skipping")
                continue
            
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
            return
            
        logger.info(f"Found {total_urls} URLs across {len(domain_urls)} domains that need crawling")
        
        # Create a fair distribution of URLs across domains
        while domain_urls:
            # Randomly select a domain that still has URLs to process
            available_domains = [d for d, data in domain_urls.items() if data['urls'] and data['available_slots'] > 0]
            if not available_domains:
                break
                
            selected_domain = random.choice(available_domains)
            domain_data = domain_urls[selected_domain]
            
            # Get the next URL for this domain
            url = domain_data['urls'].pop(0)
            domain_data['available_slots'] -= 1
            
            # Queue the URL
            await ctx['redis'].enqueue_job(
                'crawl_url',
                url_id=url.id,
                url=url.url,
                _queue_name='crawl_queue'
            )
            logger.info(f"Queued URL {url.url} for domain {selected_domain}")
            
            # Remove domain if it has no more URLs or slots
            if not domain_data['urls'] or domain_data['available_slots'] <= 0:
                del domain_urls[selected_domain] 