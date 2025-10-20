#!/usr/bin/env python3
"""Test script for JavaScript rendering functionality."""

import asyncio
import logging
from services.javascript_renderer import JavaScriptRenderer

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def test_javascript_sites():
    """Test JavaScript rendering on known SPA sites."""

    # Test URLs (known JavaScript-heavy sites)
    test_urls = [
        "https://httpbin.org/html",  # Static HTML for comparison
        "https://httpbin.org/json",  # JSON response
        # Add more test URLs as needed
    ]

    renderer = JavaScriptRenderer()

    try:
        await renderer.start()
        logger.info("JavaScript renderer started successfully")

        for url in test_urls:
            logger.info(f"\n{'='*60}")
            logger.info(f"Testing URL: {url}")
            logger.info(f"{'='*60}")

            try:
                # Test static content first
                import aiohttp
                async with aiohttp.ClientSession() as session:
                    async with session.get(url) as response:
                        static_content = await response.text()

                logger.info(f"Static content length: {len(static_content)} bytes")

                # Test JavaScript detection
                analysis = await renderer.detect_javascript_requirement(static_content)
                logger.info(f"JavaScript analysis: {analysis}")

                # Test rendering if needed
                if analysis['needs_javascript']:
                    logger.info("Attempting JavaScript rendering...")
                    js_content = await renderer.render_page(url)
                    if js_content:
                        logger.info(f"Rendered content length: {len(js_content)} bytes")
                        logger.info(f"Content improvement: {len(js_content) - len(static_content)} bytes")
                    else:
                        logger.error("JavaScript rendering failed")
                else:
                    logger.info("JavaScript rendering not needed according to analysis")

            except Exception as e:
                logger.error(f"Error testing {url}: {e}")

    finally:
        await renderer.stop()
        logger.info("JavaScript renderer stopped")

if __name__ == "__main__":
    asyncio.run(test_javascript_sites())