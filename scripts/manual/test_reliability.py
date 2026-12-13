#!/usr/bin/env python3
"""Test script to verify browser pool and reliable queue functionality."""

import asyncio
import logging
import os
import sys
from pathlib import Path

# Add the current directory to Python path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app'))

from services.browser_pool import get_browser_pool, shutdown_browser_pool
from services.reliable_queue import get_reliable_queue, ReliableTask, TaskStatus
from services.javascript_renderer import get_js_renderer
import uuid

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

async def test_browser_pool():
    """Test browser pool functionality."""
    logger.info("Testing browser pool...")

    try:
        pool = await get_browser_pool()
        stats = await pool.get_stats()
        logger.info(f"Browser pool stats: {stats}")

        # Test getting a page
        async with pool.get_page("https://example.com") as page:
            await page.goto("https://example.com")
            content = await page.content()
            logger.info(f"Successfully retrieved page content (length: {len(content)} bytes)")

        logger.info("Browser pool test completed successfully")
        return True

    except Exception as e:
        logger.error(f"Browser pool test failed: {e}")
        return False

async def test_reliable_queue():
    """Test reliable queue functionality."""
    logger.info("Testing reliable queue...")

    try:
        queue = await get_reliable_queue()

        # Create a test task
        task = ReliableTask(
            task_id=str(uuid.uuid4()),
            task_name="test_task",
            args=("test_arg",),
            kwargs={"test_key": "test_value"},
            priority=5
        )

        # Enqueue the task
        task_id = await queue.enqueue(task)
        logger.info(f"Enqueued test task: {task_id}")

        # Get queue stats
        stats = await queue.get_queue_stats()
        logger.info(f"Queue stats: {stats}")

        # Simulate task completion
        await queue.complete_task(task_id)
        logger.info("Test task marked as completed")

        # Check stats again
        stats = await queue.get_queue_stats()
        logger.info(f"Updated queue stats: {stats}")

        logger.info("Reliable queue test completed successfully")
        return True

    except Exception as e:
        logger.error(f"Reliable queue test failed: {e}")
        return False

async def test_javascript_renderer():
    """Test JavaScript renderer functionality."""
    logger.info("Testing JavaScript renderer...")

    try:
        renderer = await get_js_renderer()

        # Test JavaScript detection
        test_html = """
        <html>
        <head><title>Test</title></head>
        <body>
            <div id="app"></div>
            <script src="bundle.js"></script>
            <script>
                // React app
                ReactDOM.render(<App />, document.getElementById('app'));
            </script>
        </body>
        </html>
        """

        analysis = await renderer.detect_javascript_requirement(test_html)
        logger.info(f"JavaScript detection result: {analysis}")

        if analysis['needs_javascript']:
            logger.info("JavaScript rendering would be triggered for this content")
        else:
            logger.info("JavaScript rendering would not be triggered for this content")

        logger.info("JavaScript renderer test completed successfully")
        return True

    except Exception as e:
        logger.error(f"JavaScript renderer test failed: {e}")
        return False

async def main():
    """Run all tests."""
    logger.info("Starting reliability and resource management tests...")

    tests = [
        ("Reliable Queue", test_reliable_queue),
        ("JavaScript Renderer", test_javascript_renderer),
        ("Browser Pool", test_browser_pool),
    ]

    results = {}

    for test_name, test_func in tests:
        logger.info(f"\n{'='*50}")
        logger.info(f"Running {test_name} test...")
        logger.info(f"{'='*50}")

        try:
            results[test_name] = await test_func()
        except Exception as e:
            logger.error(f"{test_name} test encountered unexpected error: {e}")
            results[test_name] = False

    # Cleanup
    logger.info("\nCleaning up resources...")
    try:
        await shutdown_browser_pool()
        logger.info("Browser pool shutdown completed")
    except Exception as e:
        logger.error(f"Error during cleanup: {e}")

    # Print results
    logger.info(f"\n{'='*50}")
    logger.info("TEST RESULTS SUMMARY")
    logger.info(f"{'='*50}")

    all_passed = True
    for test_name, passed in results.items():
        status = "✅ PASSED" if passed else "❌ FAILED"
        logger.info(f"{test_name}: {status}")
        if not passed:
            all_passed = False

    if all_passed:
        logger.info("\n🎉 All tests passed! The system is ready for reliable operation.")
    else:
        logger.error("\n⚠️  Some tests failed. Please review the implementation.")

    return all_passed

if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)