"""Page Analysis Service for LLM-based content analysis and parsing."""
import json
import logging
from typing import Dict, Any, Optional
from database import AsyncSessionLocal
from models.crawl import URL, ParserLog
from services.llm_parse import parse_page_with_llm, get_llm_service

logger = logging.getLogger(__name__)

class PageAnalysisService:
    """Service for analyzing web pages using LLM and storing results."""

    def __init__(self):
        """Initialize the page analysis service."""
        self.llm_service = None

    def _get_llm_service(self):
        """Get or create LLM service instance."""
        if self.llm_service is None:
            self.llm_service = get_llm_service()
        return self.llm_service

    async def analyze_page(self, url: str, html_content: str, url_id: int, crawl_log_id: int) -> Dict[str, Any]:
        """
        Analyze a web page using LLM for classification and content extraction.

        Args:
            url: The URL being analyzed
            html_content: Raw HTML content
            url_id: URL database ID
            crawl_log_id: Crawl log database ID

        Returns:
            Dictionary with analysis results
        """
        logger.info(f"Starting LLM analysis for URL: {url}")

        try:
            # Step 1: Classify the page type
            logger.info("Classifying page type with LLM")
            classification_result = parse_page_with_llm(html_content, "classify")

            # Step 2: Extract product information (regardless of classification)
            logger.info("Extracting product information with LLM")
            product_extraction_result = parse_page_with_llm(html_content, "product_info")

            # Determine overall result
            page_type = classification_result.get("page_type", "other") if isinstance(classification_result, dict) else "other"
            confidence = classification_result.get("confidence", 0) if isinstance(classification_result, dict) else 0

            # Check if product extraction was successful
            is_product_page = (
                isinstance(product_extraction_result, dict) and
                product_extraction_result.get("is_product_page", False)
            )

            # Extract product data if available
            product_data = None
            if is_product_page:
                product_data = product_extraction_result.get("product", {})

            # Determine parser status
            if is_product_page and product_data:
                parser_status = "SUCCESS"
                parser_type = "product"
            elif page_type in ["category", "homepage", "blog"]:
                parser_status = "SUCCESS"
                parser_type = page_type
            else:
                parser_status = "SUCCESS"  # Still successful, just not a product page
                parser_type = "other"

            # Prepare the complete analysis result
            analysis_result = {
                "url": url,
                "page_type": page_type,
                "confidence": confidence,
                "is_product_page": is_product_page,
                "classification": classification_result,
                "product_extraction": product_extraction_result,
                "product_data": product_data,
                "parser_status": parser_status,
                "parser_type": parser_type
            }

            # Store results in database
            await self._store_analysis_results(
                url_id=url_id,
                crawl_log_id=crawl_log_id,
                analysis_result=analysis_result
            )

            logger.info(f"LLM analysis completed for {url}. Type: {page_type}, Product: {is_product_page}")
            return analysis_result

        except Exception as e:
            logger.error(f"Error during LLM analysis for {url}: {e}", exc_info=True)

            # Store error result
            error_result = {
                "url": url,
                "page_type": "error",
                "confidence": 0,
                "is_product_page": False,
                "error": str(e),
                "parser_status": "FAILED",
                "parser_type": "error"
            }

            await self._store_analysis_results(
                url_id=url_id,
                crawl_log_id=crawl_log_id,
                analysis_result=error_result
            )

            return error_result

    async def _store_analysis_results(self, url_id: int, crawl_log_id: int, analysis_result: Dict[str, Any]):
        """
        Store analysis results in the ParserLog table.

        Args:
            url_id: URL database ID
            crawl_log_id: Crawl log database ID
            analysis_result: Complete analysis result dictionary
        """
        try:
            async with AsyncSessionLocal() as db:
                # Create parser log entry
                parser_log = ParserLog(
                    url_id=url_id,
                    parser_type=analysis_result.get("parser_type", "unknown"),
                    parser_status=analysis_result.get("parser_status", "FAILED"),
                    parser_error_trace=analysis_result.get("error"),
                    parser_output=json.dumps(analysis_result, indent=2)
                )

                db.add(parser_log)
                await db.commit()

                # Update URL with last parser log reference
                url_obj = await db.get(URL, url_id)
                if url_obj:
                    url_obj.last_parser_log_id = parser_log.id
                    await db.commit()

                logger.info(f"Stored analysis results in ParserLog ID: {parser_log.id}")

        except Exception as e:
            logger.error(f"Error storing analysis results: {e}", exc_info=True)

    async def get_analysis_summary(self, url_id: int) -> Optional[Dict[str, Any]]:
        """
        Get the latest analysis summary for a URL.

        Args:
            url_id: URL database ID

        Returns:
            Analysis summary or None if not found
        """
        try:
            async with AsyncSessionLocal() as db:
                url_obj = await db.get(URL, url_id)
                if not url_obj or not url_obj.last_parser_log_id:
                    return None

                parser_log = await db.get(ParserLog, url_obj.last_parser_log_id)
                if not parser_log or not parser_log.parser_output:
                    return None

                # Parse the stored JSON output
                return json.loads(parser_log.parser_output)

        except Exception as e:
            logger.error(f"Error retrieving analysis summary for URL {url_id}: {e}")
            return None