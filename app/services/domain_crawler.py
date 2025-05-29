import asyncio
import json
import logging
import aiosqlite
from datetime import datetime
from typing import List, Dict, Optional, Tuple, Set
import aiohttp
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import os
from pathlib import Path
import random
from openai import AsyncOpenAI
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse
import gzip

load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class DomainCrawler:
    def __init__(self, domain: str, openai_api_key: Optional[str] = None, max_concurrent_requests: int = 5, request_delay: float = 1.0):
        """Initialize the domain crawler with all necessary components"""
        logger.info(f"Initializing DomainCrawler for domain: {domain}")
        self.domain = domain
        self.base_url = f"https://{domain}" if not domain.startswith(('http://', 'https://')) else domain
        self.openai_client = AsyncOpenAI(api_key=openai_api_key or os.getenv('OPENAI_API_KEY'))
        
        # Create data directory structure
        self.data_dir = Path("data")
        self.domain_dir = self.data_dir / domain
        self.db_path = str(self.domain_dir / "crawl_data.db")
        self.log_db_path = str(self.domain_dir / "crawl_logs.db")
        self.products_db_path = str(self.domain_dir / "products.db")
        
        # Ensure directories exist
        self.domain_dir.mkdir(parents=True, exist_ok=True)
        
        # Rate limiting parameters
        self.max_concurrent_requests = max_concurrent_requests
        self.request_delay = request_delay
        self.semaphore = asyncio.Semaphore(max_concurrent_requests)
        
        # Session management
        self.session = None
        self.tried_urls: Set[str] = set()
        
        logger.info(f"DomainCrawler initialized with database paths: {self.db_path}, {self.log_db_path}, {self.products_db_path}")

    async def _init_db(self):
        """Initialize all required databases"""
        logger.info("Initializing databases...")
        
        # Initialize main database (crawl queue and sitemap)
        async with aiosqlite.connect(self.db_path) as db:
            try:
                # Create sitemap table
                await db.execute('''
                CREATE TABLE IF NOT EXISTS sitemaps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE,
                    last_modified TEXT,
                    refresh_rate TEXT,
                    created_at TEXT
                )
                ''')
                
                # Create URLs table
                await db.execute('''
                CREATE TABLE IF NOT EXISTS urls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE,
                    sitemap_id INTEGER,
                    last_modified TEXT,
                    change_frequency TEXT,
                    priority REAL,
                    created_at TEXT,
                    FOREIGN KEY (sitemap_id) REFERENCES sitemaps (id)
                )
                ''')
                
                # Create crawl_queue table with indexes
                await db.execute('''
                CREATE TABLE IF NOT EXISTS crawl_queue (
                    url TEXT PRIMARY KEY,
                    url_type TEXT,
                    crawl_status TEXT,
                    crawl_priority TEXT,
                    updated_at TEXT
                )
                ''')
                
                # Create indexes
                await db.execute('CREATE INDEX IF NOT EXISTS idx_crawl_queue_type_status ON crawl_queue(url_type, crawl_status)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_crawl_queue_priority ON crawl_queue(crawl_priority)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_crawl_queue_updated ON crawl_queue(updated_at)')
                
                await db.commit()
                logger.info("Main database initialized successfully")
            except Exception as e:
                logger.error(f"Error initializing main database: {e}")
                raise

        # Initialize log database
        async with aiosqlite.connect(self.log_db_path) as db:
            try:
                await db.execute('''
                CREATE TABLE IF NOT EXISTS crawl_log (
                    url TEXT,
                    url_content TEXT,
                    crawl_output TEXT,
                    created_at TEXT
                )
                ''')
                
                await db.execute('CREATE INDEX IF NOT EXISTS idx_crawl_log_url ON crawl_log(url)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_crawl_log_created ON crawl_log(created_at)')
                
                await db.commit()
                logger.info("Log database initialized successfully")
            except Exception as e:
                logger.error(f"Error initializing log database: {e}")
                raise

        # Initialize products database
        async with aiosqlite.connect(self.products_db_path) as db:
            try:
                await db.execute('''
                CREATE TABLE IF NOT EXISTS products (
                    url TEXT PRIMARY KEY,
                    title TEXT,
                    description TEXT,
                    currency TEXT,
                    price REAL,
                    metadata TEXT,
                    availability TEXT,
                    updated_at TEXT
                )
                ''')
                
                await db.execute('CREATE INDEX IF NOT EXISTS idx_products_price ON products(price)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_products_updated ON products(updated_at)')
                
                await db.commit()
                logger.info("Products database initialized successfully")
            except Exception as e:
                logger.error(f"Error initializing products database: {e}")
                raise

    async def _init_session(self):
        """Initialize aiohttp session if not exists"""
        if self.session is None:
            self.session = aiohttp.ClientSession()

    async def _close_session(self):
        """Close aiohttp session if exists"""
        if self.session:
            await self.session.close()
            self.session = None

    async def _make_request(self, url: str, max_retries: int = 3) -> Optional[str]:
        """Make an HTTP request with rate limiting and retries"""
        async with self.semaphore:
            for attempt in range(max_retries):
                try:
                    # Add jitter to the delay to prevent thundering herd
                    delay = self.request_delay * (1 + random.random() * 0.1)
                    await asyncio.sleep(delay)
                    
                    timeout = aiohttp.ClientTimeout(total=30)  # 30 second timeout
                    headers = {
                        'Accept-Encoding': 'gzip, deflate',
                        'User-Agent': 'DomainCrawler/1.0'
                    }
                    
                    async with self.session.get(url, timeout=timeout, headers=headers) as response:
                        if response.status == 200:
                            content = await response.read()
                            
                            # Check if content is gzipped
                            content_type = response.headers.get('content-type', '').lower()
                            is_gzipped = (
                                'gzip' in content_type or 
                                'application/gzip' in content_type or 
                                (url.endswith('.gz') and content.startswith(b'\x1f\x8b'))
                            )
                            
                            if is_gzipped:
                                try:
                                    content = gzip.decompress(content)
                                except Exception as e:
                                    logger.error(f"Error decompressing gzipped content from {url}: {e}")
                                    return None
                            
                            try:
                                return content.decode('utf-8')
                            except UnicodeDecodeError:
                                logger.error(f"Failed to decode content from {url} as UTF-8")
                                return None
                        elif response.status == 429:  # Too Many Requests
                            retry_after = int(response.headers.get('Retry-After', 60))
                            logger.warning(f"Rate limited. Waiting {retry_after} seconds...")
                            await asyncio.sleep(retry_after)
                            continue
                        else:
                            logger.warning(f"Request failed with status {response.status} for {url}")
                            if attempt < max_retries - 1:
                                await asyncio.sleep(2 ** attempt)  # Exponential backoff
                                continue
                            return None
                except asyncio.TimeoutError:
                    logger.warning(f"Request timed out for {url}")
                    if attempt < max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    return None
                except Exception as e:
                    logger.error(f"Error making request to {url}: {e}")
                    if attempt < max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    return None
            return None

    async def update_sitemap(self):
        """Update sitemap and URLs database"""
        logger.info(f"Starting sitemap update for domain: {self.domain}")
        
        # Initialize database
        await self._init_db()
        
        async with aiohttp.ClientSession() as session:
            self.session = session
            
            # Get robots.txt
            robots_url = f"{self.base_url}/robots.txt"
            robots_txt = await self._make_request(robots_url)
            if robots_txt:
                logger.info("Successfully fetched robots.txt")
                # TODO: Implement robots.txt parsing and rule enforcement
            
            # Start with sitemap.xml
            sitemap_url = f"{self.base_url}/sitemap.xml"
            logger.info(f"Processing main sitemap: {sitemap_url}")
            
            # Process the sitemap recursively
            await self._process_sitemap_recursively(sitemap_url)
            
            logger.info("Sitemap update completed successfully")

    async def _process_sitemap_recursively(self, sitemap_url: str, parent_sitemap_id: Optional[int] = None, processed_urls: Optional[Set[str]] = None):
        """Recursively process a sitemap, handling both sitemap indexes and URL sitemaps"""
        if processed_urls is None:
            processed_urls = set()
            
        if sitemap_url in processed_urls:
            logger.info(f"Skipping already processed sitemap: {sitemap_url}")
            return
            
        processed_urls.add(sitemap_url)
        logger.info(f"Processing sitemap recursively: {sitemap_url}")
        
        # Store sitemap info
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute('''
                INSERT OR IGNORE INTO sitemaps (url, created_at)
                VALUES (?, datetime('now'))
                ''', (sitemap_url,))
                
                async with db.execute('SELECT id FROM sitemaps WHERE url = ?', (sitemap_url,)) as cursor:
                    row = await cursor.fetchone()
                    sitemap_id = row[0]
                
                await db.commit()
            except Exception as e:
                logger.error(f"Error storing sitemap {sitemap_url}: {e}")
                return
        
        # Parse the sitemap
        content = await self._make_request(sitemap_url)
        if not content:
            logger.warning(f"Could not fetch sitemap: {sitemap_url}")
            return

        try:
            root = ET.fromstring(content)
            
            # Check if this is a sitemap index
            if 'sitemapindex' in root.tag:
                logger.info(f"Found sitemap index with sub-sitemaps")
                sitemap_tasks = []
                for sitemap in root.findall('.//{*}sitemap'):
                    sitemap_url = sitemap.find('{*}loc').text
                    if sitemap_url not in processed_urls:
                        sitemap_tasks.append(self._process_sitemap_recursively(sitemap_url, sitemap_id, processed_urls))
                
                if sitemap_tasks:
                    await asyncio.gather(*sitemap_tasks)
            elif 'urlset' in root.tag:
                # This is a URL sitemap (urlset), store the URLs
                urls = [{
                    'url': url.find('{*}loc').text,
                    'last_modified': url.find('{*}lastmod').text if url.find('{*}lastmod') is not None else None,
                    'change_frequency': url.find('{*}changefreq').text if url.find('{*}changefreq') is not None else None,
                    'priority': url.find('{*}priority').text if url.find('{*}priority') is not None else None
                } for url in root.findall('.//{*}url')]
                
                # Store URLs
                async with aiosqlite.connect(self.db_path) as db:
                    try:
                        current_time = datetime.utcnow().isoformat()
                        values = [(
                            url_data['url'],
                            sitemap_id,
                            url_data.get('last_modified'),
                            url_data.get('change_frequency'),
                            url_data.get('priority'),
                            current_time
                        ) for url_data in urls]

                        await db.executemany('''
                        INSERT OR IGNORE INTO urls 
                        (url, sitemap_id, last_modified, change_frequency, priority, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ''', values)
                        
                        await db.commit()
                        logger.info(f"Stored {len(urls)} URLs from sitemap")
                    except Exception as e:
                        logger.error(f"Error storing URLs: {e}")
            else:
                logger.warning(f"Unknown sitemap format for {sitemap_url}")
                
        except Exception as e:
            logger.error(f"Error parsing sitemap {sitemap_url}: {e}")

    async def sync_sitemap_urls(self):
        """Sync URLs from sitemap table to crawl_queue"""
        logger.info("Syncing sitemap URLs to crawl queue")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute('''
                INSERT OR IGNORE INTO crawl_queue (url, crawl_priority, updated_at)
                SELECT url, 'HIGH', datetime('now')
                FROM urls
                WHERE url NOT IN (SELECT url FROM crawl_queue)
                ''')
                
                new_urls = db.total_changes
                await db.commit()
                logger.info(f"Added {new_urls} new URLs to crawl queue")
            except Exception as e:
                logger.error(f"Error syncing sitemap URLs: {e}")
                raise

    async def analyze_page(self, url: str) -> Tuple[bool, Optional[Dict]]:
        """Analyze a page to determine if it's a product page and generate parser if needed"""
        logger.info(f"Analyzing page: {url}")
        
        # Fetch page content
        content = await self._make_request(url)
        if not content:
            logger.warning(f"Failed to fetch content from {url}")
            return False, None

        # Analyze page content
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
            response = await self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": content}
                ],
                response_format={"type": "json_object"}
            )
            analysis = json.loads(response.choices[0].message.content)
            
            if analysis["is_product_page"] and analysis["confidence"] > 80:
                # Generate parser for this product page
                parser_code = await self._generate_parser(content)
                if parser_code:
                    # Save parser to file
                    parser_path = self.domain_dir / "generated_parser.py"
                    with open(parser_path, "w") as f:
                        f.write(parser_code)
                    logger.info(f"Generated and saved parser for {url}")
                    return True, analysis
            
            return False, analysis
        except Exception as e:
            logger.error(f"Error analyzing page {url}: {e}")
            return False, None

    async def _generate_parser(self, html_content: str) -> Optional[str]:
        """Generate a Python class for parsing product information"""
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
           - Always normalize whitespace in text fields
           - Replace multiple spaces with single spaces
           - Remove leading/trailing whitespace
           - Ensure proper spacing after punctuation
           - Handle HTML entities and special characters properly
           - Use BeautifulSoup's get_text() with strip=True and separator=' ' for clean text extraction
           - For details and description, maintain paragraph structure with proper line breaks

        Return only the Python code, no explanations, no markdown code block markers."""

        try:
            response = await self.openai_client.chat.completions.create(
                model="gpt-4.1-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"HTML content to analyze:\n{html_content}"}
                ]
            )
            parser_code = response.choices[0].message.content.strip()
            
            # Clean up the response
            parser_code = parser_code.replace('```python', '').replace('```', '').strip()
            
            logger.info("Successfully generated product parser")
            return parser_code
        except Exception as e:
            logger.error(f"Error generating product parser: {e}")
            return None

    async def process_url(self, url: str) -> Tuple[bool, Optional[Dict]]:
        """Process a single URL"""
        logger.info(f"Processing URL: {url}")
        
        # Fetch page content
        content = await self._make_request(url)
        if not content:
            logger.warning(f"Failed to fetch content from {url}")
            await self._update_crawl_status(url, 'PRODUCT', 'FAILED', 'HIGH')
            await self._log_crawl(url, '', {'error': 'Failed to fetch content'})
            return False, None

        # Execute parser
        parser_path = self.domain_dir / "generated_parser.py"
        if not parser_path.exists():
            logger.error(f"Parser file not found at {parser_path}")
            await self._update_crawl_status(url, 'PRODUCT', 'FAILED', 'HIGH')
            await self._log_crawl(url, '', {'error': 'Parser file not found'})
            return False, None
            
        try:
            with open(parser_path, "r") as f:
                parser_code = f.read()
            
            # Create a new namespace for execution
            namespace = {}
            exec(parser_code, namespace)
            
            # Get the ProductParser class and create instance
            parser_class = namespace['ProductParser']
            parser = parser_class()
            
            # Process the HTML
            result = await parser.process(content)
            
            # Log the crawl attempt
            await self._log_crawl(url, content, result)
            
            if not result.get('is_product_page', False):
                logger.info(f"URL {url} is not a product page")
                await self._update_crawl_status(url, 'OTHERS', 'DONE', 'NORMAL')
                return False, None

            # Store product data
            product_data = result.get('product', {})
            await self._store_product_data(url, product_data)
            await self._update_crawl_status(url, 'PRODUCT', 'DONE', 'NORMAL')
            
            logger.info(f"Successfully processed {url}")
            return True, product_data
            
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error processing {url}: {error_msg}")
            await self._update_crawl_status(url, 'PRODUCT', 'FAILED', 'HIGH')
            await self._log_crawl(url, content, {'error': error_msg})
            return False, None

    async def _update_crawl_status(self, url: str, url_type: str, crawl_status: str, crawl_priority: str):
        """Update crawl status in database"""
        logger.info(f"Updating crawl status for {url}")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute('''
                UPDATE crawl_queue
                SET url_type = ?,
                    crawl_status = ?,
                    crawl_priority = ?,
                    updated_at = datetime('now')
                WHERE url = ?
                ''', (url_type, crawl_status, crawl_priority, url))
                
                await db.commit()
                logger.info(f"Updated crawl status for {url}")
            except Exception as e:
                logger.error(f"Error updating crawl status: {e}")
                raise

    async def _store_product_data(self, url: str, product_data: Dict):
        """Store product data in database"""
        logger.info(f"Storing product data for {url}")
        async with aiosqlite.connect(self.products_db_path) as db:
            try:
                await db.execute('''
                INSERT OR REPLACE INTO products (
                    url, title, description, currency, price, metadata, availability, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ''', (
                    url,
                    product_data.get('title'),
                    product_data.get('description'),
                    product_data.get('currency'),
                    product_data.get('price'),
                    json.dumps(product_data.get('metadata', {})),
                    product_data.get('availability', "UNKNOWN")
                ))
                
                await db.commit()
                logger.info(f"Stored product data for {url}")
            except Exception as e:
                logger.error(f"Error storing product data: {e}")
                raise

    async def _log_crawl(self, url: str, content: str, output: Dict):
        """Log crawl attempt"""
        logger.info(f"Logging crawl for {url}")
        async with aiosqlite.connect(self.log_db_path) as db:
            try:
                await db.execute('''
                INSERT INTO crawl_log (url, url_content, crawl_output, created_at)
                VALUES (?, ?, ?, datetime('now'))
                ''', (url, content, json.dumps(output)))
                
                await db.commit()
                logger.info(f"Logged crawl for {url}")
            except Exception as e:
                logger.error(f"Error logging crawl: {e}")
                raise

    async def crawl_batch(self, batch_size: int = 10):
        """Crawl a batch of URLs"""
        logger.info(f"Starting batch crawl with size {batch_size}")
        
        # Initialize databases
        await self._init_db()
        
        # Sync sitemap URLs first
        await self.sync_sitemap_urls()
        
        # Get batch of URLs to crawl
        async with aiosqlite.connect(self.db_path) as db:
            try:
                async with db.execute('''
                SELECT url FROM crawl_queue
                WHERE (url_type IS NULL OR url_type = 'PRODUCT')
                AND (crawl_status IS NULL OR crawl_status = 'DONE')
                ORDER BY 
                    CASE crawl_priority
                        WHEN 'HIGH' THEN 1
                        WHEN 'NORMAL' THEN 2
                        WHEN 'LOW' THEN 3
                        ELSE 4
                    END,
                    updated_at ASC
                LIMIT ?
                ''', (batch_size,)) as cursor:
                    rows = await cursor.fetchall()
                    urls = [row[0] for row in rows]
            except Exception as e:
                logger.error(f"Error getting crawl batch: {e}")
                return
        
        # Process URLs in parallel while respecting rate limits
        tasks = [self.process_url(url) for url in urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Log results
        success_count = 0
        for url, result in zip(urls, results):
            if isinstance(result, Exception):
                logger.error(f"Error processing {url}: {result}")
            elif result[0]:  # result[0] is the success boolean
                success_count += 1
        
        logger.info(f"Batch crawl completed. Successfully processed {success_count}/{len(urls)} URLs")

    async def run(self, update_sitemap: bool = False):
        """Run the complete crawling process"""
        logger.info(f"Starting complete crawling process for domain: {self.domain}")
        
        try:
            # Initialize session
            await self._init_session()
            
            # Update sitemap if requested
            if update_sitemap:
                await self.update_sitemap()
            
            # Start continuous crawling
            while True:
                await self.crawl_batch(batch_size=100)
                await asyncio.sleep(60)  # Wait a minute between batches
                
        except Exception as e:
            logger.error(f"Error in crawling process: {e}")
        finally:
            await self._close_session()

async def main():
    """Main entry point"""
    import sys
    if len(sys.argv) != 2:
        logger.error("Invalid number of arguments")
        print("Usage: python domain_crawler.py <domain>")
        sys.exit(1)
    
    domain = sys.argv[1]
    crawler = DomainCrawler(domain)
    
    try:
        await crawler.run(update_sitemap=True)
    except KeyboardInterrupt:
        logger.info("Crawling process interrupted by user")
    except Exception as e:
        logger.error(f"Error in main process: {e}")
    finally:
        await crawler._close_session()

if __name__ == "__main__":
    asyncio.run(main()) 