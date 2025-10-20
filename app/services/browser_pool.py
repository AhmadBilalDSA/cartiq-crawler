"""Browser connection pool for reliable JavaScript rendering with resource management."""
import asyncio
import logging
import time
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from contextlib import asynccontextmanager
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

@dataclass
class BrowserInstance:
    """Represents a browser instance in the pool."""
    browser: Browser
    created_at: float = field(default_factory=time.time)
    contexts: List[BrowserContext] = field(default_factory=list)
    active_pages: int = 0
    max_pages: int = 10
    is_healthy: bool = True

    def can_accept_work(self) -> bool:
        """Check if this browser can accept more work."""
        return self.is_healthy and self.active_pages < self.max_pages

    def add_context(self, context: BrowserContext):
        """Add a context to this browser."""
        self.contexts.append(context)

    async def cleanup_context(self, context: BrowserContext):
        """Clean up a specific context."""
        try:
            if context in self.contexts:
                await context.close()
                self.contexts.remove(context)
                logger.debug(f"Cleaned up browser context")
        except Exception as e:
            logger.warning(f"Error cleaning up context: {e}")

    async def cleanup_all_contexts(self):
        """Clean up all contexts in this browser."""
        for context in self.contexts.copy():
            await self.cleanup_context(context)

    async def close(self):
        """Close the browser and all its contexts."""
        try:
            await self.cleanup_all_contexts()
            if self.browser:
                await self.browser.close()
                logger.debug("Browser instance closed")
        except Exception as e:
            logger.error(f"Error closing browser: {e}")

class BrowserPool:
    """Pool of browser instances for efficient JavaScript rendering."""

    def __init__(self,
                 min_browsers: int = 2,
                 max_browsers: int = 5,
                 max_browser_age: int = 3600,  # 1 hour
                 context_timeout: int = 30):
        """
        Initialize browser pool.

        Args:
            min_browsers: Minimum number of browsers to maintain
            max_browsers: Maximum number of browsers to create
            max_browser_age: Maximum age of browser in seconds before recycling
            context_timeout: Timeout for browser contexts in seconds
        """
        self.min_browsers = min_browsers
        self.max_browsers = max_browsers
        self.max_browser_age = max_browser_age
        self.context_timeout = context_timeout * 1000  # Convert to milliseconds

        self.browsers: List[BrowserInstance] = []
        self.playwright = None
        self._lock = asyncio.Lock()
        self._initialized = False
        self._cleanup_task = None

    async def initialize(self):
        """Initialize the browser pool."""
        if self._initialized:
            return

        async with self._lock:
            if self._initialized:
                return

            logger.info(f"Initializing browser pool (min: {self.min_browsers}, max: {self.max_browsers})")

            try:
                self.playwright = await async_playwright().start()

                # Create minimum number of browsers
                for i in range(self.min_browsers):
                    await self._create_browser()

                # Start cleanup task
                self._cleanup_task = asyncio.create_task(self._cleanup_loop())

                self._initialized = True
                logger.info(f"Browser pool initialized with {len(self.browsers)} browsers")

            except Exception as e:
                logger.error(f"Failed to initialize browser pool: {e}")
                await self.shutdown()
                raise

    async def _create_browser(self) -> BrowserInstance:
        """Create a new browser instance."""
        try:
            browser = await self.playwright.chromium.launch(
                headless=os.getenv("JS_RENDERER_HEADLESS", "true").lower() == "true",
                args=[
                    '--no-sandbox',
                    '--disable-dev-shm-usage',
                    '--disable-gpu',
                    '--disable-web-security',
                    '--disable-features=VizDisplayCompositor',
                    '--memory-pressure-off',  # Reduce memory pressure
                    '--max_old_space_size=512'  # Limit memory usage
                ]
            )

            instance = BrowserInstance(browser=browser)
            self.browsers.append(instance)

            logger.debug(f"Created new browser instance (total: {len(self.browsers)})")
            return instance

        except Exception as e:
            logger.error(f"Failed to create browser instance: {e}")
            raise

    async def _get_available_browser(self) -> Optional[BrowserInstance]:
        """Get an available browser instance or create one if needed."""
        # Find an existing browser that can accept work
        for browser_instance in self.browsers:
            if browser_instance.can_accept_work():
                return browser_instance

        # If no available browsers and we can create more
        if len(self.browsers) < self.max_browsers:
            try:
                return await self._create_browser()
            except Exception as e:
                logger.error(f"Failed to create additional browser: {e}")

        # Wait for an existing browser to become available
        for _ in range(10):  # Wait up to 5 seconds
            await asyncio.sleep(0.5)
            for browser_instance in self.browsers:
                if browser_instance.can_accept_work():
                    return browser_instance

        logger.warning("No available browsers in pool")
        return None

    @asynccontextmanager
    async def get_page(self, url: str = None):
        """
        Context manager to get a page for rendering.

        Usage:
            async with browser_pool.get_page() as page:
                await page.goto(url)
                content = await page.content()
        """
        if not self._initialized:
            await self.initialize()

        browser_instance = await self._get_available_browser()
        if not browser_instance:
            raise RuntimeError("No available browsers in pool")

        context = None
        page = None

        try:
            # Create new context for this task
            context = await browser_instance.browser.new_context(
                viewport={'width': 1280, 'height': 720},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                extra_http_headers={
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.5'
                }
            )

            browser_instance.add_context(context)
            browser_instance.active_pages += 1

            # Create page in the context
            page = await context.new_page()
            page.set_default_timeout(self.context_timeout)

            logger.debug(f"Created page for {url} (active: {browser_instance.active_pages})")

            yield page

        except Exception as e:
            logger.error(f"Error in browser page context: {e}")
            browser_instance.is_healthy = False
            raise

        finally:
            # Cleanup
            try:
                if page:
                    await page.close()

                if context:
                    await browser_instance.cleanup_context(context)

                browser_instance.active_pages = max(0, browser_instance.active_pages - 1)

                logger.debug(f"Cleaned up page for {url} (active: {browser_instance.active_pages})")

            except Exception as e:
                logger.error(f"Error cleaning up page: {e}")

    async def _cleanup_loop(self):
        """Background task to clean up old and unhealthy browsers."""
        while self._initialized:
            try:
                await asyncio.sleep(300)  # Check every 5 minutes
                await self._cleanup_browsers()
            except Exception as e:
                logger.error(f"Error in cleanup loop: {e}")

    async def _cleanup_browsers(self):
        """Clean up old and unhealthy browsers."""
        current_time = time.time()
        browsers_to_remove = []

        for browser_instance in self.browsers:
            # Check if browser is too old or unhealthy
            age = current_time - browser_instance.created_at
            if (age > self.max_browser_age or
                not browser_instance.is_healthy or
                browser_instance.active_pages == 0 and len(self.browsers) > self.min_browsers):

                if browser_instance.active_pages == 0:  # Only remove if no active work
                    browsers_to_remove.append(browser_instance)

        # Remove old browsers
        for browser_instance in browsers_to_remove:
            try:
                await browser_instance.close()
                self.browsers.remove(browser_instance)
                logger.info(f"Removed old/unhealthy browser (remaining: {len(self.browsers)})")
            except Exception as e:
                logger.error(f"Error removing browser: {e}")

        # Ensure minimum browsers
        while len(self.browsers) < self.min_browsers:
            try:
                await self._create_browser()
            except Exception as e:
                logger.error(f"Error creating replacement browser: {e}")
                break

    async def get_stats(self) -> Dict[str, Any]:
        """Get browser pool statistics."""
        total_contexts = sum(len(b.contexts) for b in self.browsers)
        total_active_pages = sum(b.active_pages for b in self.browsers)
        healthy_browsers = sum(1 for b in self.browsers if b.is_healthy)

        return {
            "total_browsers": len(self.browsers),
            "healthy_browsers": healthy_browsers,
            "total_contexts": total_contexts,
            "total_active_pages": total_active_pages,
            "min_browsers": self.min_browsers,
            "max_browsers": self.max_browsers
        }

    async def shutdown(self):
        """Shutdown the browser pool and clean up resources."""
        logger.info("Shutting down browser pool")

        self._initialized = False

        # Cancel cleanup task
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass

        # Close all browsers
        for browser_instance in self.browsers.copy():
            try:
                await browser_instance.close()
            except Exception as e:
                logger.error(f"Error closing browser during shutdown: {e}")

        self.browsers.clear()

        # Stop playwright
        if self.playwright:
            try:
                await self.playwright.stop()
            except Exception as e:
                logger.error(f"Error stopping playwright: {e}")

        logger.info("Browser pool shutdown complete")

# Global browser pool instance
_browser_pool: Optional[BrowserPool] = None

async def get_browser_pool() -> BrowserPool:
    """Get or create the global browser pool."""
    global _browser_pool
    if _browser_pool is None:
        _browser_pool = BrowserPool(
            min_browsers=int(os.getenv("BROWSER_POOL_MIN", "2")),
            max_browsers=int(os.getenv("BROWSER_POOL_MAX", "5")),
            max_browser_age=int(os.getenv("BROWSER_MAX_AGE", "3600")),
            context_timeout=int(os.getenv("JS_RENDERER_TIMEOUT", "30"))
        )
        await _browser_pool.initialize()
    return _browser_pool

async def shutdown_browser_pool():
    """Shutdown the global browser pool."""
    global _browser_pool
    if _browser_pool:
        await _browser_pool.shutdown()
        _browser_pool = None