import asyncio
import json
import logging
import re
import aiosqlite
from typing import Dict, List, Optional, Tuple, Set
from openai import AsyncOpenAI
import os
from bs4 import BeautifulSoup
import aiohttp
from dotenv import load_dotenv
import inspect
import textwrap
from pathlib import Path
import random

load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class PageAnalyzer:
    def __init__(self, domain: str, openai_api_key: Optional[str] = None, max_concurrent_requests: int = 5, request_delay: float = 1.0):
        logger.info(f"Initializing PageAnalyzer for domain: {domain}")
        self.domain = domain
        self.openai_client = AsyncOpenAI(api_key=openai_api_key or os.getenv('OPENAI_API_KEY'))
        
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
            self.session = aiohttp.ClientSession()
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

        system_prompt = """You are a URL analyzer that helps identify product pages from a list of URLs.
        Given a list of URLs and previously tried URLs, select the URL that is most likely to be a product page.
        Consider these factors:
        1. URLs containing product-related terms (e.g., /product/, /item/, /p/, etc.)
        2. URLs with product IDs or SKUs
        3. URLs that don't contain terms like /cart/, /checkout/, /account/, etc.
        4. URLs that haven't been tried before
        
        Return ONLY the selected URL, nothing else."""

        try:
            logger.debug("Sending request to OpenAI for URL analysis")
            print(f"URLs to analyze:\n{json.dumps(urls, indent=2)}\n\nPreviously tried URLs:\n{json.dumps(list(self.tried_urls), indent=2)}")
            response = await self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"URLs to analyze:\n{json.dumps(urls, indent=2)}\n\nPreviously tried URLs:\n{json.dumps(list(self.tried_urls), indent=2)}"}
                ]
            )
            selected_url = response.choices[0].message.content.strip()
            if selected_url in urls:
                logger.info(f"Selected potential product URL: {selected_url}")
                return selected_url
            logger.warning(f"Selected URL {selected_url} not found in provided URLs")
            return None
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
        system_prompt = """You are a web page analyzer that determines if a page is a product page and what data can be extracted.
        Analyze the provided HTML content and return a JSON object with:
        1. is_product_page: boolean indicating if this is a product page
        2. confidence: number between 0-100 indicating confidence in the assessment
        3. extractable_fields: list of fields that can be extracted (e.g., title, price, description, etc.)
        
        Consider these factors:
        - Presence of product-specific elements (price, add to cart, product images)
        - Product metadata (title, description, specifications)
        - Product-related content structure
        - Absence of non-product page elements (blog posts, category listings, etc.)
        
        Return ONLY the JSON object, nothing else."""

        try:
            logger.debug("Sending request to OpenAI for page analysis")
            response = await self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": html_content}
                ],
                response_format={"type": "json_object"}
            )
            analysis = json.loads(response.choices[0].message.content)
            logger.info(f"Page analysis completed. Is product page: {analysis['is_product_page']}, Confidence: {analysis['confidence']}")
            logger.debug(f"Extractable fields: {analysis['extractable_fields']}")
            return analysis
        except Exception as e:
            logger.error(f"Error analyzing page content: {e}")
            return {"is_product_page": False, "confidence": 0, "extractable_fields": []}

    async def extract_potential_product_links(self, html_content: str, current_url: str) -> List[str]:
        """Extract potential product page links from the current page"""
        logger.info("Extracting potential product links from page")
        
        system_prompt = """You are a web page analysis expert. Analyze the HTML content and extract URLs that are likely to be product pages.
        Consider:
        1. Links that contain product-related keywords in their URL or text
        2. Links that point to individual item pages
        3. Links that are likely to contain product details
        
        Return a JSON array of URLs only. If no potential product links are found, return an empty array."""

        try:
            logger.debug("Sending request to OpenAI for link extraction")
            response = await self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Current page URL: {current_url}\n\nHTML content:\n{html_content}"}
                ],
                response_format={"type": "json_object"}
            )
            links = json.loads(response.choices[0].message.content)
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
            len(analysis["extractable_fields"]) >= 5):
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

class ProductParserGenerator:
    def __init__(self, openai_api_key: Optional[str] = None):
        self.openai_client = AsyncOpenAI(api_key=openai_api_key or os.getenv('OPENAI_API_KEY'))
        logger.info("Initialized ProductParserGenerator")

    async def generate_parser(self, html_content: str) -> str:
        """Generate a Python class for parsing product information from the given HTML"""
        logger.info("Generating product parser")
        
        system_prompt = """You are an expert at writing Python code for web scraping. Create an async Python class called ProductParser that can extract product information from HTML content.
        The class should have a single async method called 'process' that takes HTML text as input and returns a dictionary with the following structure:
        {
            "is_product_page": bool,  # Whether this is definitely a product page
            "product": {
                "title": str,  # Product title
                "description": str,  # Product description
                "details": Optional[str],  # Additional product details/specifications
                "delivery_details": Optional[str],  # Shipping/delivery information
                "images": List[str],  # List of image URLs
                "variants": List[Dict],  # List of variant information (size, color, etc.)
                "sale_price": Optional[float],  # Current sale price
                "actual_price": Optional[float],  # Original price
                "rating": Optional[float],  # Product rating (0-5)
                "reviews": Optional[List[Dict]],  # List of review information
                "in_stock": Optional[bool]  # Whether the product is in stock
            }
        }

        Requirements:
        1. Use BeautifulSoup for HTML parsing
        2. Include robust error handling
        3. Add detailed comments explaining the parsing logic
        4. Include checks to verify it's a product page
        5. Handle missing fields gracefully
        6. Use async/await for any potential async operations
        7. Include type hints
        8. Add logging for debugging
        9. Text Processing Requirements:
           - Always normalize whitespace in text fields (title, description, details, etc.)
           - Replace multiple spaces with single spaces
           - Remove leading/trailing whitespace
           - Ensure proper spacing after punctuation
           - Handle HTML entities and special characters properly
           - Use BeautifulSoup's get_text() with strip=True and separator=' ' for clean text extraction
           - For details and description, maintain paragraph structure with proper line breaks

        Return only the Python code, no explanations, no markdown code block markers."""

        try:
            logger.debug("Sending request to OpenAI for parser generation")
            response = await self.openai_client.chat.completions.create(
                model="gpt-4.1-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"HTML content to analyze:\n{html_content}"}
                ]
            )
            parser_code = response.choices[0].message.content.strip()
            
            # Clean up the response by removing markdown code block markers
            parser_code = re.sub(r'^```python\s*', '', parser_code)
            parser_code = re.sub(r'\s*```$', '', parser_code)
            
            logger.info("Successfully generated product parser")
            return parser_code
        except Exception as e:
            logger.error(f"Error generating product parser: {e}")
            return None

    async def execute_parser(self, parser_code: str, html_content: str, max_retries: int = 3) -> Dict:
        """Execute the generated parser on the given HTML content with retry mechanism"""
        logger.info("Executing product parser")
        
        for attempt in range(max_retries):
            try:
                # Create a new namespace for execution
                namespace = {}
                
                # Execute the parser code
                exec(parser_code, namespace)
                
                # Get the ProductParser class
                parser_class = namespace['ProductParser']
                
                # Create instance and process the HTML
                parser = parser_class()
                result = await parser.process(html_content)
                
                logger.info("Successfully executed product parser")
                return result
            except Exception as e:
                error_msg = str(e)
                logger.error(f"Error executing product parser (attempt {attempt + 1}/{max_retries}): {error_msg}")
                
                if attempt < max_retries - 1:
                    logger.info("Attempting to generate fixed parser...")
                    # Generate new parser with error information
                    fixed_parser_code = await self.generate_parser_with_error(html_content, error_msg, parser_code)
                    if fixed_parser_code:
                        parser_code = fixed_parser_code
                        continue
                
                # If we're out of retries or couldn't generate a fixed parser
                return {
                    "is_product_page": False,
                    "product": {},
                    "error": error_msg,
                    "attempt": attempt + 1
                }

    async def generate_parser_with_error(self, html_content: str, error_msg: str, previous_code: str) -> Optional[str]:
        """Generate a fixed parser based on the error encountered"""
        logger.info("Generating fixed parser based on error")
        
        system_prompt = """You are an expert at writing Python code for web scraping. Fix the provided parser code that encountered an error.
        The parser should extract product information from HTML content and return a dictionary with the following structure:
        {
            "is_product_page": bool,  # Whether this is definitely a product page
            "product": {
                "title": str,  # Product title
                "description": str,  # Product description
                "details": Optional[str],  # Additional product details/specifications
                "delivery_details": Optional[str],  # Shipping/delivery information
                "images": List[str],  # List of image URLs
                "variants": List[Dict],  # List of variant information (size, color, etc.)
                "sale_price": Optional[float],  # Current sale price
                "actual_price": Optional[float],  # Original price
                "rating": Optional[float],  # Product rating (0-5)
                "reviews": Optional[List[Dict]],  # List of review information
                "in_stock": Optional[bool]  # Whether the product is in stock
            }
        }

        Requirements:
        1. Use BeautifulSoup for HTML parsing
        2. Include robust error handling
        3. Add detailed comments explaining the parsing logic
        4. Include checks to verify it's a product page
        5. Handle missing fields gracefully
        6. Use async/await for any potential async operations
        7. Include type hints
        8. Add logging for debugging
        9. Text Processing Requirements:
           - Always normalize whitespace in text fields (title, description, details, etc.)
           - Replace multiple spaces with single spaces
           - Remove leading/trailing whitespace
           - Ensure proper spacing after punctuation
           - Handle HTML entities and special characters properly
           - Use BeautifulSoup's get_text() with strip=True and separator=' ' for clean text extraction
           - For details and description, maintain paragraph structure with proper line breaks

        The previous parser encountered this error:
        {error_msg}

        Return only the fixed Python code, no explanations, no markdown code block markers."""

        try:
            logger.debug("Sending request to OpenAI for fixed parser generation")
            response = await self.openai_client.chat.completions.create(
                model="gpt-4.1-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Previous parser code:\n{previous_code}\n\nHTML content to analyze:\n{html_content}"}
                ]
            )
            fixed_parser_code = response.choices[0].message.content.strip()
            
            # Clean up the response by removing markdown code block markers
            fixed_parser_code = re.sub(r'^```python\s*', '', fixed_parser_code)
            fixed_parser_code = re.sub(r'\s*```$', '', fixed_parser_code)
            
            logger.info("Successfully generated fixed parser")
            return fixed_parser_code
        except Exception as e:
            logger.error(f"Error generating fixed parser: {e}")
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
