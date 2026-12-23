"""HTTP sessions for fetching crawl targets.

Crawl targets come from third-party sitemaps, robots.txt files and redirects, so
they are untrusted. Sessions made here only connect to public (globally routable)
addresses over http(s): host names are resolved and non-public answers are
dropped, IP-literal hosts are checked directly, and every redirect target is
checked before it is followed.
"""
import ipaddress
import socket
from typing import Any, Dict, List
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver
from utils.crawler_identity import crawler_user_agent


class BlockedDestination(aiohttp.ClientError):
    """The URL points at a scheme or address the crawler must not fetch."""


def is_public_ip(address: str) -> bool:
    """Whether `address` is a globally routable IP address."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> str:
    """Return `url` if it may be fetched, else raise BlockedDestination.

    Host names are accepted here (they are checked again when resolved);
    IP-literal hosts must be public.
    """
    parts = urlsplit(str(url))
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise BlockedDestination(f"not an http(s) URL: {url}")
    if host == "localhost" or host.endswith(".localhost"):
        raise BlockedDestination(f"non-public host: {host}")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return str(url)
    if not is_public_ip(host):
        raise BlockedDestination(f"non-public address: {host}")
    return str(url)


class PublicResolver(AbstractResolver):
    """A resolver that only returns public addresses."""

    def __init__(self, inner: AbstractResolver = None):
        self._inner = inner or DefaultResolver()

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> List[Dict[str, Any]]:
        answers = await self._inner.resolve(host, port, family)
        public = [a for a in answers if is_public_ip(a["host"])]
        if not public:
            raise BlockedDestination(f"{host} does not resolve to a public address")
        return public

    async def close(self) -> None:
        await self._inner.close()


async def _on_request_start(session, ctx, params) -> None:
    check_url(str(params.url))


async def _on_request_redirect(session, ctx, params) -> None:
    location = params.response.headers.get("Location") or params.response.headers.get("URI")
    if location:
        check_url(urljoin(str(params.response.url), location))


def public_session(**kwargs) -> aiohttp.ClientSession:
    """An aiohttp ClientSession restricted to public http(s) destinations."""
    trace = aiohttp.TraceConfig()
    trace.on_request_start.append(_on_request_start)
    trace.on_request_redirect.append(_on_request_redirect)
    kwargs.setdefault("connector", aiohttp.TCPConnector(resolver=PublicResolver()))
    kwargs.setdefault("trust_env", False)
    kwargs.setdefault("headers", {"User-Agent": crawler_user_agent()})
    return aiohttp.ClientSession(trace_configs=[trace], **kwargs)
