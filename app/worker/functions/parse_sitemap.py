from typing import Dict
import logging
from sqlalchemy import select
from models.crawl import URL, URLType
from database import AsyncSessionLocal
import hashlib

logger = logging.getLogger(__name__)


async def parse_sitemap(content: str, domain_id: int) -> Dict:
    """Parse sitemap content and extract URLs"""
    import xml.etree.ElementTree as ET
    from urllib.parse import urlparse
    
    logger.info("Starting sitemap parsing")
    try:
        root = ET.fromstring(content)
        urls_found = [] 
        urls_skipped = 0
        
        # Handle both sitemap index and regular sitemaps
        if 'sitemapindex' in root.tag:
            logger.info("Processing sitemap index")
            # This is a sitemap index
            for sitemap in root.findall('.//{*}sitemap'):
                loc_elem = sitemap.find('{*}loc')
                sitemap_url = (loc_elem.text or "").strip() if loc_elem is not None else ""
                if not sitemap_url:
                    logger.warning("Skipping sitemap entry with missing or empty <loc>")
                    urls_skipped += 1
                    continue   
                logger.debug(f"Found sitemap URL: {sitemap_url}")
                urls_found.append({
                    'url': sitemap_url,
                    'url_type': URLType.SITEMAP,
                    'content_category': 'sitemap',
                    'url_frequency': 20
                })
        else:
            logger.info("Processing regular sitemap")
            # This is a regular sitemap with URLs
            for url in root.findall('.//{*}url'):
                loc_elem = url.find('{*}loc')
                page_url = (loc_elem.text or "").strip() if loc_elem is not None else ""
                if not page_url:
                    logger.warning("Skipping sitemap entry with missing or empty <loc>")
                    urls_skipped += 1
                    continue
                logger.debug(f"Found page URL: {page_url}")
                urls_found.append({
                    'url': page_url,
                    'url_type': URLType.PAGE,
                    'content_category': None,  # Will be determined later
                    'url_frequency': 20
                })
        
        logger.info(f"Found {len(urls_found)} URLs in sitemap")
        
        hashed_urls = [
            (url_data, hashlib.md5(url_data['url'].encode()).hexdigest())
            for url_data in urls_found
        ]
        unique_hashes = list({url_hash for _, url_hash in hashed_urls})
        existing_hashes = set()
        batch_size = 500

        # Insert new URLs into database
        async with AsyncSessionLocal() as db:
            for start in range(0, len(unique_hashes), batch_size):
                chunk = unique_hashes[start:start + batch_size]
                existing_result = await db.execute(
                    select(URL.url_hash).where(URL.url_hash.in_(chunk))
                )
                existing_hashes.update(existing_result.scalars().all())

            new_urls_count = 0
            bulk_url_hashes = set()
            for url_data, url_hash in hashed_urls:
                logger.debug("URL and hash: %s, %s", url_data['url'], url_hash)
                if url_hash not in existing_hashes and url_hash not in bulk_url_hashes:
                    # Create new URL entry
                    new_url = URL(
                        url=url_data['url'],
                        url_type=url_data['url_type'],
                        content_category=url_data['content_category'],
                        url_frequency=url_data['url_frequency'],
                        url_hash=url_hash,
                        domain_id=domain_id
                    )
                    db.add(new_url)
                    bulk_url_hashes.add(url_hash)
                    new_urls_count += 1
                    logger.debug(f"Added new URL to database: {url_data['url']}")
                else:
                    logger.debug(f"URL already exists in database: {url_data['url']}")
            
            await db.commit()
            logger.info(f"Successfully added {new_urls_count} new URLs to database")
        
        return {
            "status": "success",
            "urls_found": len(urls_found),
            "urls_skipped": urls_skipped,
            "urls_new": new_urls_count,
            "urls": urls_found
        }
        
    except Exception as e:
        logger.error(f"Error parsing sitemap: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e)
        } 