import logging
from typing import Dict
import json
import zlib
from database import AsyncSessionLocal
from models.crawl import URL, CrawlLog, ParserLog, URLType
from sqlalchemy import select
from .parse_sitemap import parse_sitemap
from services.llm_parse import parse_page_with_llm

# Set up logging
logger = logging.getLogger(__name__)

# Map of content categories to their parser functions
PARSER_FUNCTIONS = {
    'sitemap': parse_sitemap
}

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
                await db.commit()
                
                # Update URL's last parser info
                url_obj.last_parser_log_id = parser_log.id
                
                try:
                    # Get parser function from the map
                    parser_func = PARSER_FUNCTIONS.get(url_obj.content_category)
                    if parser_func:
                        parser_output = await parser_func(content, url_obj.domain_id)
                        
                        # Update parser log with results
                        parser_log.parser_status = "SUCCESS"
                        # Convert any URLType enums to strings before JSON serialization
                        if isinstance(parser_output, dict) and "urls" in parser_output:
                            for url_data in parser_output["urls"]:
                                if "url_type" in url_data and isinstance(url_data["url_type"], URLType):
                                    url_data["url_type"] = url_data["url_type"].value
                        parser_log.parser_output = json.dumps(parser_output)
                        
                        # Add additional metadata if available
                        if isinstance(parser_output, dict):
                            if "urls_found" in parser_output:
                                parser_log.metadata = json.dumps({
                                    "urls_found": parser_output["urls_found"]
                                })
                    else:
                        # Use LLM parsing for other content types
                        logger.info(f"Using LLM parsing for content category: {url_obj.content_category}")
                        llm_result = parse_page_with_llm(content, "product_info")
                        
                        parser_log.parser_status = "SUCCESS" if "error" not in llm_result else "FAILED"
                        parser_log.parser_output = json.dumps(llm_result)
                        
                        # Classify the page type using LLM
                        classification = parse_page_with_llm(content, "classify")
                        if "error" not in classification:
                            url_obj.content_category = classification.get("page_type", "unknown")
                        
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
                # If no content category, try to classify and parse with LLM
                logger.info(f"No content category defined for URL {url_id}, using LLM classification")
                
                # Create parser log
                parser_log = ParserLog(
                    url_id=url_id,
                    parser_type="llm_classification",
                    parser_status="PENDING"
                )
                db.add(parser_log)
                await db.commit()
                
                # Update URL's last parser info
                url_obj.last_parser_log_id = parser_log.id
                
                try:
                    # Classify the page type using LLM
                    classification = parse_page_with_llm(content, "classify")
                    if "error" not in classification:
                        url_obj.content_category = classification.get("page_type", "unknown")
                    
                    # Extract product information using LLM
                    llm_result = parse_page_with_llm(content, "product_info")
                    
                    parser_log.parser_status = "SUCCESS" if "error" not in llm_result else "FAILED"
                    parser_log.parser_output = json.dumps({
                        "classification": classification,
                        "product_info": llm_result
                    })
                    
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