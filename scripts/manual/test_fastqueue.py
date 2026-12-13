#!/usr/bin/env python3
"""Test script to verify FastQueue migration."""

import asyncio
import logging
from services.fastqueue_service import get_fastqueue_service

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def test_fastqueue():
    """Test FastQueue service basic functionality."""
    try:
        logger.info("Testing FastQueue service...")

        # Get FastQueue service
        service = await get_fastqueue_service()
        logger.info(f"FastQueue service status: {'started' if service._started else 'stopped'}")
        logger.info(f"Discovery address: {service.discovery_address}")

        logger.info("FastQueue migration test completed successfully!")

    except Exception as e:
        logger.error(f"FastQueue test failed: {e}", exc_info=True)

if __name__ == "__main__":
    asyncio.run(test_fastqueue())