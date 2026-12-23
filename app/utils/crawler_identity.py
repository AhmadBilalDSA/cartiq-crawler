"""Shared crawler identity for HTTP and browser requests."""
from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError, version

try:
    _VERSION = version("cartiq-crawler")
except PackageNotFoundError:
    _VERSION = "0.1.0"

DEFAULT_USER_AGENT = f"CartIQCrawler/{_VERSION} (+https://github.com/cartiq-ai/cartiq-crawler)"


def crawler_user_agent() -> str:
    """Return the configured crawler identity, optionally including an operator contact URL."""
    user_agent = os.getenv("CRAWLER_USER_AGENT", "").strip() or DEFAULT_USER_AGENT
    if not user_agent.startswith("CartIQCrawler/"):
        user_agent = f"{DEFAULT_USER_AGENT} {user_agent}"
    contact_url = os.getenv("CRAWLER_CONTACT_URL", "").strip()
    if contact_url:
        user_agent = f"{user_agent} +{contact_url}"
    return user_agent
