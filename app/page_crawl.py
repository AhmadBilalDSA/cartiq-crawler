import asyncio
import json
import logging
import aiosqlite
from datetime import datetime
from typing import List, Dict, Optional, Tuple
import aiohttp
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import os
from pathlib import Path
import random

from page_analysis import PageAnalyzer, ProductParserGenerator

load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class PageCrawler:
    def __init__(self, domain: str, openai_api_key: Optional[str] = None, max_concurrent_requests: int = 5, request_delay: float = 1.0):
        logger.info(f"Initializing PageCrawler for domain: {domain}")
        self.domain = domain
        
        # Create data directory structure
        self.data_dir = Path("data")
        self.domain_dir = self.data_dir / domain
        self.db_path = str(self.domain_dir / "crawl_data.db")
        self.log_db_path = str(self.domain_dir / "crawl_logs.db")
        self.products_db_path = str(self.domain_dir / "products.db")
        
        # Ensure directories exist
        self.domain_dir.mkdir(parents=True, exist_ok=True)
        
        self.session = None
        self.page_analyzer = PageAnalyzer(domain, openai_api_key, max_concurrent_requests, request_delay)
        self.parser_generator = ProductParserGenerator(openai_api_key)
        
        # Rate limiting parameters
        self.max_concurrent_requests = max_concurrent_requests
        self.request_delay = request_delay
        self.semaphore = asyncio.Semaphore(max_concurrent_requests)
        
        logger.info(f"Initialized PageCrawler with database paths: {self.db_path}, {self.log_db_path}, and {self.products_db_path}")

    async def _init_db(self):
        """Initialize SQLite databases with required tables"""
        logger.info("Initializing databases...")
        
        # Initialize main database (crawl queue)
        async with aiosqlite.connect(self.db_path) as db:
            try:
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
                
                # Create indexes for frequently queried fields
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
                # Create crawl_log table
                await db.execute('''
                CREATE TABLE IF NOT EXISTS crawl_log (
                    url TEXT,
                    url_content TEXT,
                    crawl_output TEXT,
                    created_at TEXT
                )
                ''')
                
                # Create index for log queries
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
                # Create products table with indexes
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
                
                # Create indexes for product queries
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

    async def sync_sitemap_urls(self):
        """Sync URLs from sitemap table to crawl_queue"""
        logger.info("Syncing sitemap URLs to crawl queue")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                # Get URLs from sitemap that are not in crawl_queue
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

    async def get_crawl_batch(self, batch_size: int = 10) -> List[str]:
        """Get a batch of URLs to crawl"""
        logger.info(f"Getting batch of {batch_size} URLs to crawl")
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
                    logger.info(f"Retrieved {len(urls)} URLs for crawling")
                    return urls
            except Exception as e:
                logger.error(f"Error getting crawl batch: {e}")
                return []

    async def fetch_page_content(self, url: str) -> Optional[str]:
        """Fetch page content"""
        logger.info(f"Fetching content from {url}")
        await self._init_session()
        
        async with self.semaphore:
            try:
                # Add jitter to the delay to prevent thundering herd
                delay = self.request_delay * (1 + random.random() * 0.1)
                await asyncio.sleep(delay)
                
                async with self.session.get(url, timeout=30) as response:
                    if response.status == 200:
                        content = await response.text()
                        logger.info(f"Successfully fetched content from {url}")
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

    async def update_crawl_status(self, url: str, url_type: str, crawl_status: str, crawl_priority: str):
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

    async def store_product_data(self, url: str, product_data: Dict):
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

    async def log_crawl(self, url: str, content: str, output: Dict):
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

    async def process_url(self, url: str) -> Tuple[bool, Optional[Dict]]:
        """Process a single URL"""
        logger.info(f"Processing URL: {url}")
        
        # Fetch page content
        content = await self.fetch_page_content(url)
        if not content:
            logger.warning(f"Failed to fetch content from {url}")
            await self.update_crawl_status(url, 'PRODUCT', 'FAILED', 'HIGH')
            await self.log_crawl(url, '', {'error': 'Failed to fetch content'})
            return False, None

        # Execute parser
        # Read from generated_parser.py in domain directory
        parser_path = self.domain_dir / "generated_parser.py"
        if not parser_path.exists():
            logger.error(f"Parser file not found at {parser_path}")
            await self.update_crawl_status(url, 'PRODUCT', 'FAILED', 'HIGH')
            await self.log_crawl(url, '', {'error': 'Parser file not found'})
            return False, None
            
        with open(parser_path, "r") as f:
            parser_code = f.read()
        result = await self.parser_generator.execute_parser(parser_code, content)
        
        # Log the crawl attempt
        await self.log_crawl(url, content, result)
        
        if not result.get('is_product_page', False):
            logger.info(f"URL {url} is not a product page")
            await self.update_crawl_status(url, 'OTHERS', 'DONE', 'NORMAL')
            return False, None

        # Store product data
        product_data = result.get('product', {})
        await self.store_product_data(url, product_data)
        await self.update_crawl_status(url, 'PRODUCT', 'DONE', 'NORMAL')
        
        logger.info(f"Successfully processed {url}")
        return True, product_data

    async def crawl_batch(self, batch_size: int = 10):
        """Crawl a batch of URLs"""
        logger.info(f"Starting batch crawl with size {batch_size}")
        
        # Initialize databases
        await self._init_db()
        
        # Sync sitemap URLs first
        await self.sync_sitemap_urls()
        
        # Get batch of URLs to crawl
        urls = await self.get_crawl_batch(batch_size)
        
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

async def main():
    logger.info("Starting main execution")
    if len(sys.argv) != 2:
        logger.error("Invalid number of arguments")
        print("Usage: python page_crawl.py <domain>")
        sys.exit(1)
    
    domain = sys.argv[1]
    crawler = PageCrawler(domain)
    
    try:
        await crawler.crawl_batch(batch_size=1000)
    finally:
        await crawler._close_session()
    
    logger.info("Main execution completed")

if __name__ == "__main__":
    import sys
    asyncio.run(main())
