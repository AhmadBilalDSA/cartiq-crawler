import asyncio
import json
import logging
import re
import aiosqlite
from typing import Dict, List, Optional, Tuple, Set
import os
from bs4 import BeautifulSoup
import aiohttp
from utils.safe_http import public_session
from dotenv import load_dotenv
import inspect
import textwrap
from pathlib import Path
import random
from services.llm_parse import parse_page_with_llm

load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class PageAnalyzer:
    def __init__(self, domain: str, max_concurrent_requests: int = 5, request_delay: float = 1.0):
        logger.info(f"Initializing PageAnalyzer for domain: {domain}")
        self.domain = domain
        
        # Create data directory structure
        self.data_dir = Path("data")
        self.domain_dir = self.data_dir / domain
        self.db_path = str(self.domain_dir / "crawl_data.db")
        
        # Ensure directories exist
        self.domain_dir.mkdir(parents=True, exist_ok=True)
        
        self.session = None
        self.tried_urls: Set[str] = set()
        
        # Rate limiting parameters
        self.max_concurrent_requests = max_concurrent_requests
        self.request_delay = request_delay
        self.semaphore = asyncio.Semaphore(max_concurrent_requests)
        
        logger.info(f"PageAnalyzer initialized successfully with database path: {self.db_path}")

    async def _init_session(self):
        """Initialize aiohttp session if not exists"""
        logger.debug("Checking if session needs initialization")
        if self.session is None:
            logger.info("Creating new aiohttp ClientSession")
            self.session = public_session()
            logger.debug("Session created successfully")
        else:
            logger.debug("Session already exists, skipping initialization")

    async def _close_session(self):
        """Close aiohttp session if exists"""
        if self.session:
            logger.info("Closing aiohttp session")
            await self.session.close()
            self.session = None
            logger.debug("Session closed successfully")
        else:
            logger.debug("No active session to close")

    async def get_urls_batch(self, batch_size: int = 500) -> List[str]:
        """Fetch a batch of URLs from the database"""
        logger.info(f"Fetching batch of {batch_size} URLs from database")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                logger.debug(f"Current tried URLs count: {len(self.tried_urls)}")
                # Get URLs that haven't been tried yet
                async with db.execute('''
                    SELECT url FROM urls 
                    WHERE url NOT IN (
                        SELECT value FROM json_each(?)
                    )
                    ORDER BY RANDOM()
                    LIMIT ?
                ''', (json.dumps(list(self.tried_urls)), batch_size)) as cursor:
                    rows = await cursor.fetchall()
                    urls = [row[0] for row in rows]
                    logger.info(f"Successfully fetched {len(urls)} new URLs from database")
                    if len(urls) < batch_size:
                        logger.warning(f"Retrieved fewer URLs than requested batch size: {len(urls)} < {batch_size}")
                    return urls
            except Exception as e:
                logger.error(f"Database error while fetching URLs: {e}")
                return []

    async def select_potential_product_url(self, urls: List[str]) -> Optional[str]:
        """Select one URL that is most likely to be a product page"""
        if not urls:
            logger.warning("No URLs provided for selection")
            return None

        try:
            logger.debug("Using LLM to analyze URLs for product page selection")
            # For now, we'll just return the first URL since we're using LLM parsing
            # In a more advanced implementation, we could use the LLM to score URLs
            selected_url = urls[0] if urls else None
            if selected_url:
                logger.info(f"Selected potential product URL: {selected_url}")
            return selected_url
        except Exception as e:
            logger.error(f"Error selecting potential product URL: {e}")
            return None

    async def fetch_page_content(self, url: str) -> Optional[str]:
        """Fetch and return the HTML content of a page"""
        logger.info(f"Fetching content from URL: {url}")
        await self._init_session()
        
        async with self.semaphore:
            try:
                # Add jitter to the delay to prevent thundering herd
                delay = self.request_delay * (1 + random.random() * 0.1)
                await asyncio.sleep(delay)
                
                logger.debug(f"Making HTTP request to {url}")
                async with self.session.get(url, timeout=30) as response:
                    if response.status == 200:
                        content = await response.text()
                        logger.info(f"Successfully fetched content from {url} (length: {len(content)} bytes)")
                        return content
                    elif response.status == 429:  # Too Many Requests
                        retry_after = int(response.headers.get('Retry-After', 60))
                        logger.warning(f"Rate limited. Waiting {retry_after} seconds...")
                        await asyncio.sleep(retry_after)
                        return None
                    logger.warning(f"Failed to fetch {url}: Status {response.status}")
                    return None
            except Exception as e:
                logger.error(f"Error fetching {url}: {e}")
                return None

    async def analyze_page_content(self, html_content: str) -> Dict:
        """Analyze page content to determine if it's a product page with extractable data"""
        logger.info("Analyzing page content with LLM")
        
        try:
            # Use LLM to classify and extract product information
            classification = parse_page_with_llm(html_content, "classify")
            product_info = parse_page_with_llm(html_content, "product_info")
            
            # Determine if it's a product page based on classification
            is_product_page = classification.get("page_type") == "product" if isinstance(classification, dict) else False
            confidence = classification.get("confidence", 0) if isinstance(classification, dict) else 0
            
            # Extract fields from product info
            extractable_fields = []
            if isinstance(product_info, dict) and product_info.get("is_product_page"):
                product_data = product_info.get("product", {})
                if isinstance(product_data, dict):
                    extractable_fields = [k for k, v in product_data.items() if v is not None]
            
            result = {
                "is_product_page": is_product_page,
                "confidence": confidence,
                "extractable_fields": extractable_fields,
                "classification": classification,
                "product_info": product_info
            }
            
            logger.info(f"Page analysis completed. Is product page: {is_product_page}, Confidence: {confidence}")
            logger.debug(f"Extractable fields: {extractable_fields}")
            return result
        except Exception as e:
            logger.error(f"Error analyzing page content: {e}")
            return {"is_product_page": False, "confidence": 0, "extractable_fields": []}

    async def extract_potential_product_links(self, html_content: str, current_url: str) -> List[str]:
        """Extract potential product page links from the current page"""
        logger.info("Extracting potential product links from page")
        
        try:
            # Parse HTML with BeautifulSoup
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Extract all links
            links = []
            for link in soup.find_all('a', href=True):
                href = link['href']
                # Convert relative URLs to absolute URLs
                if href.startswith('/'):
                    from urllib.parse import urljoin
                    href = urljoin(current_url, href)
                elif not href.startswith(('http://', 'https://')):
                    continue  # Skip invalid URLs
                
                # Simple filtering for product-like URLs
                # This could be enhanced with LLM-based link analysis
                if any(keyword in href.lower() for keyword in ['product', 'item', 'p/', 'product/', 'item/']):
                    links.append(href)
            
            logger.info(f"Extracted {len(links)} potential product links")
            return links
        except Exception as e:
            logger.error(f"Error extracting potential product links: {e}")
            return []

    async def find_product_page(self, max_attempts: int = 10) -> Tuple[Optional[str], Optional[Dict]]:
        """Find a product page with extractable data"""
        logger.info(f"Starting product page search with max {max_attempts} attempts")
        
        # Get batch of URLs
        urls = await self.get_urls_batch(max_attempts)
        if not urls:
            logger.error("No more URLs to try")
            return None, None

        # Process URLs in parallel while respecting rate limits
        tasks = []
        for url in urls:
            self.tried_urls.add(url)
            tasks.append(self._process_single_url(url))
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Find the first successful result
        for url, result in zip(urls, results):
            if isinstance(result, Exception):
                logger.error(f"Error processing {url}: {result}")
                continue
                
            if result and result[0] and result[1]:  # (url, analysis) tuple
                logger.info(f"Found suitable product page: {url}")
                logger.debug(f"Page analysis details: {json.dumps(result[1], indent=2)}")
                return result[0], result[1]
        
        logger.info("No suitable product page found in batch")
        return None, None

    async def _process_single_url(self, url: str) -> Optional[Tuple[str, Dict]]:
        """Process a single URL to check if it's a product page"""
        logger.debug(f"Processing URL: {url}")
        
        # Fetch and analyze page content
        content = await self.fetch_page_content(url)
        if not content:
            logger.warning(f"Failed to fetch content from {url}")
            return None

        analysis = await self.analyze_page_content(content)
        
        # Check if it's a good product page
        if (analysis["is_product_page"] and 
            analysis["confidence"] > 80 and 
            len(analysis["extractable_fields"]) >= 3):  # Reduced threshold for LLM
            return url, analysis

        # If not a product page, extract potential product links
        logger.info(f"URL {url} not suitable, extracting potential product links")
        potential_links = await self.extract_potential_product_links(content, url)
        
        # Add new potential links to the database
        if potential_links:
            async with aiosqlite.connect(self.db_path) as db:
                try:
                    await db.executemany(
                        'INSERT OR IGNORE INTO urls (url) VALUES (?)',
                        [(link,) for link in potential_links]
                    )
                    await db.commit()
                    logger.info(f"Added {len(potential_links)} new potential product links to database")
                except Exception as e:
                    logger.error(f"Database error while adding new links: {e}")

        logger.info(f"URL {url} not suitable (confidence: {analysis['confidence']}, fields: {len(analysis['extractable_fields'])})")
        return None

async def main():
    logger.info("Starting main execution")
    if len(sys.argv) != 2:
        logger.error("Invalid number of arguments")
        print("Usage: python page_analysis.py <domain>")
        sys.exit(1)
    
    domain = sys.argv[1]
    analyzer = PageAnalyzer(domain)
    
    try:
        url, analysis = await analyzer.find_product_page()
        if url and analysis:
            print(f"Found product page: {url}")
            print(f"Analysis: {json.dumps(analysis, indent=2)}")
        else:
            print("No suitable product page found")
    finally:
        await analyzer._close_session()
    
    logger.info("Main execution completed")

if __name__ == "__main__":
    import sys
    asyncio.run(main())
