import asyncio
import json
import hashlib
import logging
from pathlib import Path
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import aiohttp
from utils.safe_http import public_session

from database import AsyncSessionLocal
from models.domain import Domain, DomainSettings, RateLimitType
from models.crawl import URL, URLType
import re

logger = logging.getLogger(__name__)

def sitemaps_from_robots(text: str) -> list[str]:
    sitemaps = []
    seen = set()
    for line in text.splitlines():
        name, separator, url = line.strip().partition(':')
        url = url.strip()
        if separator and name.strip().lower() == 'sitemap' and url and url not in seen:
            sitemaps.append(url)
            seen.add(url)
    return sitemaps


def clean_domain(domain: str) -> str:
    """Clean and validate domain string.
    
    Args:
        domain: The domain string to clean
        
    Returns:
        Cleaned domain string without protocol
        
    Raises:
        ValueError: If domain is invalid
    """
    # Remove any protocol
    domain = re.sub(r'^https?://', '', domain)
    
    # Remove any path, query params, or fragments
    domain = domain.split('/')[0]
    
    # Remove any whitespace
    domain = domain.strip()
    
    # Basic domain validation
    if not re.match(r'^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$', domain):
        raise ValueError("Invalid domain format")
        
    return domain.lower()

async def sync_domains():
    # Read all domain JSON files from the fixtures directory
    fixtures_dir = Path("fixtures/domains")
    if not fixtures_dir.exists():
        logger.error(f"Fixtures directory not found at {fixtures_dir}")
        return

    # Get all JSON files in the domains directory
    domain_files = list(fixtures_dir.glob("*.json"))
    if not domain_files:
        logger.error("No domain configuration files found in fixtures/domains directory")
        return

    logger.info(f"Found {len(domain_files)} domain configuration files")
    
    async with AsyncSessionLocal() as db_session:
        for domain_file in domain_files:
            try:
                logger.info(f"Processing domain file: {domain_file.name}")
                with open(domain_file) as f:
                    domain_data = json.load(f)

                if not isinstance(domain_data, dict) or "domain" not in domain_data or "settings" not in domain_data:
                    logger.error(f"Invalid domain configuration format in {domain_file.name}")
                    continue

                domain = clean_domain(domain_data["domain"])
                settings = domain_data["settings"]
                logger.info(f"Processing domain: {domain}")

                # Check if domain exists
                stmt = select(Domain).where(Domain.domain == domain)
                result = await db_session.execute(stmt)
                domain_obj = result.scalar_one_or_none()

                is_new_domain = False
                if not domain_obj:
                    logger.info(f"Creating new domain: {domain}")
                    # Create new domain
                    domain_obj = Domain(
                        domain=domain,
                        slug=domain.replace(".", "-"),
                        is_active=True
                    )
                    db_session.add(domain_obj)
                    await db_session.flush()
                    is_new_domain = True

                # Update or create settings
                stmt = select(DomainSettings).where(DomainSettings.domain_id == domain_obj.id)
                result = await db_session.execute(stmt)
                domain_settings = result.scalar_one_or_none()

                if domain_settings:
                    logger.info(f"Updating settings for domain: {domain}")
                    # Update existing settings
                    for key, value in settings.items():
                        if key == "rate_limit_type":
                            value = RateLimitType[value]
                        setattr(domain_settings, key, value)
                else:
                    logger.info(f"Creating new settings for domain: {domain}")
                    # Create new settings
                    settings["rate_limit_type"] = RateLimitType[settings["rate_limit_type"]]
                    domain_settings = DomainSettings(
                        domain_id=domain_obj.id,
                        **settings
                    )
                    db_session.add(domain_settings)

                # For new domains, create the initial URL entry
                if is_new_domain:
                    logger.info(f"Creating initial URL entries for new domain: {domain}")
                    sitemap_urls = []
                    robots_url = f"https://{domain}/robots.txt"
                    
                    # Get robots.txt using aiohttp
                    async with public_session() as http_session:
                        try:
                            async with http_session.get(robots_url) as response:
                                if response.status == 200:
                                    content = await response.text()
                                    sitemap_urls = sitemaps_from_robots(content)
                        except Exception as e:
                            logger.warning(f"Error fetching robots.txt for {domain}: {str(e)}")
                    
                    for sitemap_url in sitemap_urls or [f"https://{domain}/sitemap.xml"]:
                        logger.info("Seeding sitemap URL: %s", sitemap_url)
                        url_hash = hashlib.md5(sitemap_url.encode()).hexdigest()
                        logger.debug("URL and hash: %s, %s", sitemap_url, url_hash)
                        sitemap_url_obj = URL(
                            url=sitemap_url,
                            url_type=URLType.SITEMAP,
                            url_hash=url_hash,
                            url_frequency=settings["sitemap_frequency"],
                            domain_id=domain_obj.id,
                            content_category='sitemap'
                        )

                        db_session.add(sitemap_url_obj)

                await db_session.commit()
                logger.info(f"Successfully synced domain: {domain}")

            except Exception as e:
                logger.error(f"Error syncing domain from {domain_file.name}: {str(e)}", exc_info=True)
                await db_session.rollback()

if __name__ == "__main__":
    logger.info("Starting domain sync script")
    asyncio.run(sync_domains())
    logger.info("Domain sync script completed") 