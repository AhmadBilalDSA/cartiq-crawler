import logging
from typing import Dict
import json
import zlib
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, ParserLog, URLType
from sqlalchemy import select

# Set up logging
logger = logging.getLogger(__name__)

async def parse_url(ctx, url_id: int, crawl_log_id: int) -> Dict:
    """Worker function that parses a crawled URL's content"""
    logger.info(f"Parsing URL ID: {url_id}")
    
    async with AsyncSessionLocal() as db:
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
                    parser_status="PENDING"
                )
                db.add(parser_log)
                
                # Update URL's last parser info
                url_obj.last_parser_log_id = parser_log.id
                
                try:
                    # Execute premapped function if exists
                    if hasattr(ctx, f'parse_{url_obj.content_category}'):
                        parser_func = getattr(ctx, f'parse_{url_obj.content_category}')
                        parser_output = await parser_func(content)
                        
                        # Update parser log with results
                        parser_log.parser_status = "SUCCESS"
                        parser_log.parser_output = json.dumps(parser_output)
                        
                        # Add additional metadata if available
                        if isinstance(parser_output, dict):
                            if "urls_found" in parser_output:
                                parser_log.metadata = json.dumps({
                                    "urls_found": parser_output["urls_found"]
                                })
                    else:
                        parser_log.parser_status = "SKIPPED"
                        parser_log.parser_error_trace = "No parser function found for content category"
                    
                    await db.commit()
                    return {
                        "status": "success",
                        "parser_log_id": parser_log.id,
                        "parser_status": parser_log.parser_status
                    }
                except Exception as e:
                    parser_log.parser_status = "FAILED"
                    parser_log.parser_error_trace = str(e)
                    await db.commit()
                    raise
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

async def parse_sitemap(content: str) -> Dict:
    """Parse sitemap content and extract URLs"""
    import xml.etree.ElementTree as ET
    from urllib.parse import urlparse
    from models.crawl import URLType
    from database import AsyncSessionLocal
    
    try:
        root = ET.fromstring(content)
        urls_found = []
        
        # Handle both sitemap index and regular sitemaps
        if 'sitemapindex' in root.tag:
            # This is a sitemap index
            for sitemap in root.findall('.//{*}sitemap'):
                sitemap_url = sitemap.find('{*}loc').text
                urls_found.append({
                    'url': sitemap_url,
                    'url_type': URLType.SITEMAP,
                    'content_category': 'sitemap',
                    'url_frequency': 20
                })
        else:
            # This is a regular sitemap with URLs
            for url in root.findall('.//{*}url'):
                page_url = url.find('{*}loc').text
                urls_found.append({
                    'url': page_url,
                    'url_type': URLType.PAGE,
                    'content_category': None,  # Will be determined later
                    'url_frequency': 20
                })
        
        # Insert new URLs into database
        async with AsyncSessionLocal() as db:
            for url_data in urls_found:
                # Check if URL already exists
                existing_url = await db.execute(
                    select(URL).where(URL.url == url_data['url'])
                )
                if not existing_url.scalar_one_or_none():
                    # Create new URL entry
                    new_url = URL(
                        url=url_data['url'],
                        url_type=url_data['url_type'],
                        content_category=url_data['content_category'],
                        url_frequency=url_data['url_frequency'],
                        url_hash=hash(url_data['url'])
                    )
                    db.add(new_url)
            
            await db.commit()
        
        return {
            "status": "success",
            "urls_found": len(urls_found),
            "urls": urls_found
        }
        
    except Exception as e:
        logger.error(f"Error parsing sitemap: {str(e)}")
        return {
            "status": "error",
            "error": str(e)
        } 