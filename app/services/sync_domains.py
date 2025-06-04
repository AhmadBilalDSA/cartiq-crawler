import asyncio
import json
import hashlib
from pathlib import Path
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import aiohttp

from database import async_session
from models.domain import Domain, DomainSettings, RateLimitType
from models.crawl import URL, URLType
import re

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
    if not re.match(r'^[a-zA-Z0-9][a-zA-Z0-9-]{1,61}[a-zA-Z0-9]\.[a-zA-Z]{2,}$', domain):
        raise ValueError("Invalid domain format")
        
    return domain.lower()

async def sync_domains():
    # Read the fixtures file
    fixtures_path = Path("fixtures/domains.json")
    if not fixtures_path.exists():
        print("No fixtures file found at fixtures/domains.json")
        return

    with open(fixtures_path) as f:
        data = json.load(f)

    async with async_session() as session:
        for domain_data in data["domains"]:
            try:
                domain = clean_domain(domain_data["domain"])
                settings = domain_data["settings"]

                # Check if domain exists
                stmt = select(Domain).where(Domain.domain == domain)
                result = await session.execute(stmt)
                domain_obj = result.scalar_one_or_none()

                is_new_domain = False
                if not domain_obj:
                    # Create new domain
                    domain_obj = Domain(
                        domain=domain,
                        slug=domain.replace(".", "-"),
                        is_active=True
                    )
                    session.add(domain_obj)
                    await session.flush()
                    is_new_domain = True

                # Update or create settings
                stmt = select(DomainSettings).where(DomainSettings.domain_id == domain_obj.id)
                result = await session.execute(stmt)
                domain_settings = result.scalar_one_or_none()

                if domain_settings:
                    # Update existing settings
                    for key, value in settings.items():
                        if key == "rate_limit_type":
                            value = RateLimitType[value]
                        setattr(domain_settings, key, value)
                else:
                    # Create new settings
                    settings["rate_limit_type"] = RateLimitType[settings["rate_limit_type"]]
                    domain_settings = DomainSettings(
                        domain_id=domain_obj.id,
                        **settings
                    )
                    session.add(domain_settings)

                # For new domains, create the initial URL entry
                if is_new_domain:
                    sitemap_url = f"https://{domain}/sitemap.xml"
                    robots_url = f"https://{domain}/robots.txt"
                    
                    # Get robots.txt using aiohttp
                    async with aiohttp.ClientSession() as session:
                        async with session.get(robots_url) as response:
                            content = await response.text()
                    
                    # if not content the set default sitemap url
                    if content:
                        # Parse robots.txt, handle all cases
                        sitemap_url = content.split("Sitemap: ")[1].strip()
                    
                    url_hash = hashlib.md5(sitemap_url.encode()).hexdigest()
                    sitemap_url_obj = URL(
                        url=sitemap_url,
                        url_type=URLType.SITEMAP,
                        url_hash=url_hash,
                        url_frequency=settings["sitemap_frequency"],
                        domain_id=domain_obj.id,
                        content_category='sitemap'
                    )
                    session.add(sitemap_url_obj)

                await session.commit()
                print(f"Successfully synced domain: {domain}")

            except Exception as e:
                print(f"Error syncing domain {domain_data['domain']}: {str(e)}")
                await session.rollback()

if __name__ == "__main__":
    asyncio.run(sync_domains()) 