"""JavaScript rendering service using Playwright for SPA content extraction."""
import asyncio
import logging
from typing import Optional, Dict, Any, List
from playwright.async_api import Page
from services.browser_pool import get_browser_pool
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class JavaScriptRenderer:
    """Service for rendering JavaScript-heavy pages using browser pool."""

    def __init__(self, timeout: int = None):
        """
        Initialize the JavaScript renderer.

        Args:
            timeout: Page load timeout in seconds (defaults to env var)
        """
        timeout = timeout if timeout is not None else int(os.getenv("JS_RENDERER_TIMEOUT", "30"))
        self.timeout = timeout * 1000  # Convert to milliseconds
        self.browser_pool = None

    async def _get_browser_pool(self):
        """Get the browser pool instance."""
        if self.browser_pool is None:
            self.browser_pool = await get_browser_pool()
        return self.browser_pool

    async def render_page(self, url: str, wait_for_content: bool = True) -> Optional[str]:
        """
        Render a JavaScript-heavy page and return the final HTML.

        Args:
            url: URL to render
            wait_for_content: Whether to wait for dynamic content to load

        Returns:
            Rendered HTML content or None if failed
        """
        try:
            logger.info(f"Rendering JavaScript page: {url}")

            browser_pool = await self._get_browser_pool()

            async with browser_pool.get_page(url) as page:
                # Navigate to page
                logger.debug(f"Navigating to {url}")
                response = await page.goto(url, wait_until='networkidle')

                if not response:
                    logger.warning(f"No response received for {url}")
                    return None

                if response.status >= 400:
                    logger.warning(f"HTTP error {response.status} for {url}")
                    return None

                # Wait for content to load
                if wait_for_content:
                    await self._wait_for_content(page, url)

                # Get the final rendered HTML
                html_content = await page.content()
                logger.info(f"Successfully rendered page {url} (length: {len(html_content)} bytes)")

                return html_content

        except Exception as e:
            logger.error(f"Error rendering page {url}: {e}")
            return None

    async def _wait_for_content(self, page: Page, url: str):
        """Wait for dynamic content to load on the page."""
        try:
            logger.debug(f"Waiting for content to load on {url}")

            # Strategy 1: Wait for network to be idle (no requests for 500ms)
            try:
                await page.wait_for_load_state('networkidle', timeout=10000)
                logger.debug("Network idle detected")
            except Exception:
                logger.debug("Network idle timeout, continuing...")

            # Strategy 2: Wait for common e-commerce content indicators
            await self._wait_for_ecommerce_content(page)

            # Strategy 3: Additional wait for any remaining async operations
            await asyncio.sleep(2)

        except Exception as e:
            logger.debug(f"Error waiting for content: {e}")

    async def _wait_for_ecommerce_content(self, page: Page):
        """Wait for common e-commerce content elements to appear."""
        # Common selectors that indicate content has loaded
        content_selectors = [
            '[data-testid*="price"]',
            '.price',
            '[class*="price"]',
            '.product-title',
            '.product-name',
            '[class*="product"]',
            '.add-to-cart',
            '[data-testid*="product"]',
            '.buy-now',
            '.checkout'
        ]

        # Wait for any of these selectors to appear (with timeout)
        for selector in content_selectors:
            try:
                await page.wait_for_selector(selector, timeout=3000)
                logger.debug(f"Found content indicator: {selector}")
                return
            except Exception:
                continue

        logger.debug("No specific content indicators found, proceeding...")

    async def detect_javascript_requirement(self, html_content: str) -> Dict[str, Any]:
        """
        Analyze HTML content to determine if JavaScript rendering is likely needed.

        Args:
            html_content: Initial HTML content from aiohttp

        Returns:
            Dictionary with detection results
        """
        try:
            # Count various indicators
            indicators = {
                'react_components': html_content.lower().count('data-react'),
                'vue_components': html_content.lower().count('v-'),
                'angular_components': html_content.lower().count('ng-'),
                'empty_containers': html_content.lower().count('loading'),
                'spa_frameworks': 0,
                'json_ld_scripts': html_content.lower().count('application/ld+json'),
                'total_scripts': html_content.lower().count('<script'),
                'ajax_indicators': html_content.lower().count('ajax') + html_content.lower().count('xhr'),
                'content_length': len(html_content.strip())
            }

            # Check for SPA framework indicators
            spa_indicators = [
                'react', 'vue.js', 'angular', 'next.js', 'nuxt',
                'webpack', 'bundle.js', 'app.js', 'main.js'
            ]

            for indicator in spa_indicators:
                if indicator in html_content.lower():
                    indicators['spa_frameworks'] += 1

            # Calculate likelihood score (0-100)
            score = 0

            # High indicators
            if indicators['react_components'] > 0:
                score += 30
            if indicators['vue_components'] > 5:
                score += 30
            if indicators['angular_components'] > 5:
                score += 30
            if indicators['spa_frameworks'] > 2:
                score += 25

            # Medium indicators
            if indicators['empty_containers'] > 3:
                score += 15
            if indicators['total_scripts'] > 10:
                score += 10
            if indicators['ajax_indicators'] > 0:
                score += 10

            # Low content length suggests skeleton
            if indicators['content_length'] < 5000:
                score += 20

            # Cap at 100
            score = min(score, 100)

            # Use configurable threshold
            threshold = int(os.getenv("JS_DETECTION_THRESHOLD", "60"))
            needs_js = score > threshold

            logger.info(f"JavaScript requirement analysis: score={score}, needs_js={needs_js}")

            return {
                'needs_javascript': needs_js,
                'confidence_score': score,
                'indicators': indicators,
                'reasoning': self._get_reasoning(indicators, score)
            }

        except Exception as e:
            logger.error(f"Error analyzing JavaScript requirement: {e}")
            return {
                'needs_javascript': False,
                'confidence_score': 0,
                'error': str(e)
            }

    def _get_reasoning(self, indicators: Dict, score: int) -> str:
        """Generate human-readable reasoning for the decision."""
        reasons = []

        if indicators['spa_frameworks'] > 2:
            reasons.append(f"SPA framework indicators found ({indicators['spa_frameworks']})")
        if indicators['react_components'] > 0:
            reasons.append(f"React components detected ({indicators['react_components']})")
        if indicators['total_scripts'] > 10:
            reasons.append(f"High script count ({indicators['total_scripts']})")
        if indicators['content_length'] < 5000:
            reasons.append(f"Low content length ({indicators['content_length']} bytes)")
        if indicators['empty_containers'] > 3:
            reasons.append(f"Loading placeholders found ({indicators['empty_containers']})")

        if not reasons:
            reasons.append("No significant JavaScript indicators detected")

        return "; ".join(reasons)

# Global instance for reuse
_js_renderer: Optional[JavaScriptRenderer] = None

async def get_js_renderer() -> JavaScriptRenderer:
    """Get or create the global JavaScript renderer instance."""
    global _js_renderer
    if _js_renderer is None:
        _js_renderer = JavaScriptRenderer()
    return _js_renderer

async def shutdown_js_renderer():
    """Shutdown the global JavaScript renderer."""
    global _js_renderer
    if _js_renderer:
        _js_renderer = None

async def render_if_needed(url: str, initial_html: str) -> str:
    """
    Render page with JavaScript if needed, otherwise return initial HTML.

    Args:
        url: URL to potentially render
        initial_html: Initial HTML from aiohttp

    Returns:
        Final HTML content (either initial or JavaScript-rendered)
    """
    # Check if JavaScript rendering is enabled
    if not os.getenv("ENABLE_JAVASCRIPT_RENDERING", "true").lower() == "true":
        logger.debug("JavaScript rendering disabled via configuration")
        return initial_html

    try:
        renderer = await get_js_renderer()

        # Analyze if JavaScript rendering is needed
        analysis = await renderer.detect_javascript_requirement(initial_html)

        if analysis['needs_javascript']:
            logger.info(f"JavaScript rendering required for {url} (score: {analysis['confidence_score']})")
            js_html = await renderer.render_page(url)
            if js_html and len(js_html) > len(initial_html):
                logger.info(f"JavaScript rendering successful, content increased from {len(initial_html)} to {len(js_html)} bytes")
                return js_html
            else:
                logger.warning(f"JavaScript rendering failed or didn't improve content for {url}")
                return initial_html
        else:
            logger.info(f"JavaScript rendering not needed for {url} (score: {analysis['confidence_score']})")
            return initial_html

    except Exception as e:
        logger.error(f"Error in render_if_needed for {url}: {e}")
        return initial_html