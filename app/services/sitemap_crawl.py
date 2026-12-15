import aiohttp
from utils.safe_http import public_session
import asyncio
import aiosqlite
from urllib.parse import urljoin, urlparse
from datetime import datetime
import xml.etree.ElementTree as ET
from typing import List, Dict, Optional, Set
import logging
import os
from pathlib import Path
import random
from aiohttp import ClientTimeout
import gzip
import io

# Configure logging with more detailed format
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class SitemapCrawler:
    def __init__(self, domain: str, max_concurrent_requests: int = 5, request_delay: float = 1.0):
        self.domain = domain
        self.base_url = f"https://{domain}" if not domain.startswith(('http://', 'https://')) else domain
        
        # Rate limiting settings
        self.semaphore = asyncio.Semaphore(max_concurrent_requests)
        self.request_delay = request_delay
        
        # Create data directory structure
        self.data_dir = Path("data")
        self.domain_dir = self.data_dir / domain
        self.db_path = str(self.domain_dir / "crawl_data.db")
        
        # Ensure directories exist
        self.domain_dir.mkdir(parents=True, exist_ok=True)
        
        self.session = None
        logger.info(f"Initializing SitemapCrawler for domain: {self.domain}")
        logger.info(f"Database will be stored at: {self.db_path}")

    async def _init_db(self):
        """Initialize SQLite database with required tables"""
        logger.info("Initializing database...")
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
                
                await db.commit()
                logger.info("Database initialized successfully")
            except Exception as e:
                logger.error(f"Error initializing database: {e}")
                raise

    async def _make_request(self, url: str, max_retries: int = 3) -> Optional[str]:
        """Make an HTTP request with rate limiting and retries"""
        async with self.semaphore:
            for attempt in range(max_retries):
                try:
                    # Add jitter to the delay to prevent thundering herd
                    delay = self.request_delay * (1 + random.random() * 0.1)
                    await asyncio.sleep(delay)
                    
                    timeout = ClientTimeout(total=30)  # 30 second timeout
                    headers = {
                        'Accept-Encoding': 'gzip, deflate',
                        'User-Agent': 'SitemapCrawler/1.0'
                    }
                    
                    async with self.session.get(url, timeout=timeout, headers=headers) as response:
                        if response.status == 200:
                            content = await response.read()
                            
                            # Check if content is gzipped based on content-type header or file extension
                            content_type = response.headers.get('content-type', '').lower()
                            is_gzipped = (
                                'gzip' in content_type or 
                                'application/gzip' in content_type or 
                                (url.endswith('.gz') and content.startswith(b'\x1f\x8b'))  # Check gzip magic number
                            )
                            
                            if is_gzipped:
                                logger.info(f"Decompressing gzipped content from {url}")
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

    async def _get_robots_txt(self) -> Optional[str]:
        """Fetch and parse robots.txt file"""
        robots_url = f"{self.base_url}/robots.txt"
        logger.info(f"Fetching robots.txt from {robots_url}")
        content = await self._make_request(robots_url)
        if content:
            logger.info("Successfully fetched robots.txt")
            return content
        logger.warning("Could not fetch robots.txt")
        return None

    async def _parse_sitemap(self, sitemap_url: str) -> List[Dict]:
        """Parse a sitemap XML file and extract URLs"""
        logger.info(f"Parsing sitemap: {sitemap_url}")
        content = await self._make_request(sitemap_url)
        if not content:
            return []

        try:
            root = ET.fromstring(content)
            
            # Handle both sitemap index and regular sitemaps
            if 'sitemapindex' in root.tag:
                sitemaps = []
                for sitemap in root.findall('.//{*}sitemap'):
                    sitemap_data = {
                        'url': sitemap.find('{*}loc').text,
                        'last_modified': sitemap.find('{*}lastmod').text if sitemap.find('{*}lastmod') is not None else None
                    }
                    sitemaps.append(sitemap_data)
                logger.info(f"Found {len(sitemaps)} sitemaps in sitemap index")
                logger.debug("Sitemaps: %s", sitemaps)
                return sitemaps
            else:
                urls = [{
                    'url': url.find('{*}loc').text,
                    'last_modified': url.find('{*}lastmod').text if url.find('{*}lastmod') is not None else None,
                    'change_frequency': url.find('{*}changefreq').text if url.find('{*}changefreq') is not None else None,
                    'priority': url.find('{*}priority').text if url.find('{*}priority') is not None else None
                } for url in root.findall('.//{*}url')]
                logger.info(f"Found {len(urls)} URLs in sitemap")
                return urls
        except Exception as e:
            logger.error(f"Error parsing sitemap {sitemap_url}: {e}")
            return []

    async def _store_sitemap(self, sitemap_url: str, last_modified: Optional[str] = None) -> int:
        """Store sitemap information in database and return its ID"""
        logger.info(f"Storing sitemap: {sitemap_url} (last modified: {last_modified})")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                await db.execute('''
                INSERT OR IGNORE INTO sitemaps (url, last_modified, created_at)
                VALUES (?, ?, ?)
                ''', (sitemap_url, last_modified, datetime.utcnow().isoformat()))
                
                async with db.execute('SELECT id FROM sitemaps WHERE url = ?', (sitemap_url,)) as cursor:
                    row = await cursor.fetchone()
                    sitemap_id = row[0]
                
                await db.commit()
                logger.info(f"Successfully stored sitemap with ID: {sitemap_id}")
                return sitemap_id
            except Exception as e:
                logger.error(f"Error storing sitemap {sitemap_url}: {e}")
                raise

    async def _store_urls(self, urls: List[Dict], sitemap_id: int):
        """Store URLs in database using bulk insert/update"""
        logger.info(f"Storing {len(urls)} URLs for sitemap ID: {sitemap_id}")
        async with aiosqlite.connect(self.db_path) as db:
            try:
                # Prepare the data for bulk insert
                current_time = datetime.utcnow().isoformat()
                values = [(
                    url_data['url'],
                    sitemap_id,
                    url_data.get('last_modified'),
                    url_data.get('change_frequency'),
                    url_data.get('priority'),
                    current_time
                ) for url_data in urls]

                # Use a single bulk insert with ON CONFLICT DO UPDATE
                await db.executemany('''
                INSERT INTO urls 
                (url, sitemap_id, last_modified, change_frequency, priority, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    sitemap_id = excluded.sitemap_id,
                    last_modified = excluded.last_modified,
                    change_frequency = excluded.change_frequency,
                    priority = excluded.priority,
                    created_at = excluded.created_at
                ''', values)
                
                await db.commit()
                logger.info(f"Successfully stored/updated {len(urls)} URLs")
            except Exception as e:
                logger.error(f"Error storing URLs for sitemap ID {sitemap_id}: {e}")
                raise

    async def _process_sitemap_recursively(self, sitemap_url: str, parent_sitemap_id: Optional[int] = None, processed_urls: Optional[Set[str]] = None):
        """Recursively process a sitemap, handling both sitemap indexes and URL sitemaps"""
        if processed_urls is None:
            processed_urls = set()
            
        if sitemap_url in processed_urls:
            logger.info(f"Skipping already processed sitemap: {sitemap_url}")
            return
            
        processed_urls.add(sitemap_url)
        logger.info(f"Processing sitemap recursively: {sitemap_url}")
        sitemap_id = await self._store_sitemap(sitemap_url)
        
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
                # This is a URL sitemap (urlset), store the URLs and stop processing
                urls = [{
                    'url': url.find('{*}loc').text,
                    'last_modified': url.find('{*}lastmod').text if url.find('{*}lastmod') is not None else None,
                    'change_frequency': url.find('{*}changefreq').text if url.find('{*}changefreq') is not None else None,
                    'priority': url.find('{*}priority').text if url.find('{*}priority') is not None else None
                } for url in root.findall('.//{*}url')]
                logger.info(f"Found urlset with {len(urls)} URLs - stopping recursive processing")
                await self._store_urls(urls, sitemap_id)
                return
            else:
                logger.warning(f"Unknown sitemap format for {sitemap_url}")
                return
                
        except Exception as e:
            logger.error(f"Error parsing sitemap {sitemap_url}: {e}")
            return

    async def crawl(self):
        """Main crawling function"""
        logger.info(f"Starting crawl for domain: {self.domain}")
        
        # Initialize database
        await self._init_db()
        
        async with public_session() as session:
            self.session = session
            
            # Get robots.txt
            robots_txt = await self._get_robots_txt()
            if robots_txt:
                logger.info("Successfully fetched robots.txt")
                # TODO: Implement robots.txt parsing and rule enforcement
            
            # Start with sitemap.xml
            sitemap_url = f"{self.base_url}/sitemap.xml"
            logger.info(f"Processing main sitemap: {sitemap_url}")
            
            # Process the sitemap recursively with concurrent processing
            await self._process_sitemap_recursively(sitemap_url)
            
            logger.info("Crawl completed successfully")

async def main(domain: str):
    logger.info(f"Starting crawler for domain: {domain}")
    # Configure rate limiting: max 5 concurrent requests, 1 second delay between requests
    crawler = SitemapCrawler(domain, max_concurrent_requests=5, request_delay=1.0)
    await crawler.crawl()

if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        logger.error("Invalid number of arguments")
        logger.error("Usage: python crawl.py <domain>")
        sys.exit(1)
    
    domain = sys.argv[1]
    asyncio.run(main(domain))
