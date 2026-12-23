from types import SimpleNamespace

import pytest
from aiohttp import web

from utils.safe_http import (
    BlockedDestination,
    PublicResolver,
    _on_request_redirect,
    check_url,
    is_public_ip,
    public_session,
)


@pytest.mark.parametrize("ip", ["8.8.8.8", "93.184.216.34", "2606:4700::1111"])
def test_public_addresses(ip):
    assert is_public_ip(ip)


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254", "100.64.0.1",
     "0.0.0.0", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "224.0.0.1", "not-an-ip"],
)
def test_non_public_addresses(ip):
    assert not is_public_ip(ip)


@pytest.mark.parametrize(
    "url", ["https://example.com/sitemap.xml", "http://shop.example.com:8080/p/1", "https://8.8.8.8/"]
)
def test_allowed_urls(url):
    assert check_url(url) == url


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://example.com/", "http://127.0.0.1:6379/", "http://169.254.169.254/latest/",
     "http://[::1]/", "http://localhost/", "http://api.localhost/", "http://10.1.2.3/", "http:///nohost"],
)
def test_blocked_urls(url):
    with pytest.raises(BlockedDestination):
        check_url(url)


class FakeResolver:
    def __init__(self, *addresses):
        self.addresses = addresses

    async def resolve(self, host, port=0, family=0):
        return [{"hostname": host, "host": a, "port": port, "family": family, "proto": 0, "flags": 0}
                for a in self.addresses]

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_resolver_drops_private_answers():
    answers = await PublicResolver(FakeResolver("10.0.0.1", "93.184.216.34")).resolve("example.com", 443)
    assert [a["host"] for a in answers] == ["93.184.216.34"]


@pytest.mark.asyncio
async def test_resolver_refuses_names_with_only_private_answers():
    with pytest.raises(BlockedDestination):
        await PublicResolver(FakeResolver("127.0.0.1", "::1")).resolve("internal.example", 80)


@pytest.mark.asyncio
async def test_redirect_to_internal_address_is_refused():
    response = SimpleNamespace(url="https://example.com/a", headers={"Location": "http://169.254.169.254/latest/"})
    with pytest.raises(BlockedDestination):
        await _on_request_redirect(None, None, SimpleNamespace(response=response))
    ok = SimpleNamespace(url="https://example.com/a", headers={"Location": "/b"})
    await _on_request_redirect(None, None, SimpleNamespace(response=ok))


@pytest.mark.asyncio
async def test_session_does_not_connect_to_loopback():
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="internal"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with public_session() as session:
            with pytest.raises(BlockedDestination):
                await session.get(f"http://127.0.0.1:{port}/")
            with pytest.raises(BlockedDestination):
                await session.get(f"http://localhost:{port}/")
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_public_session_uses_configured_crawler_user_agent(monkeypatch):
    from utils.crawler_identity import DEFAULT_USER_AGENT, crawler_user_agent

    monkeypatch.delenv("CRAWLER_USER_AGENT", raising=False)
    monkeypatch.delenv("CRAWLER_CONTACT_URL", raising=False)
    async with public_session() as session:
        assert session.headers["User-Agent"] == DEFAULT_USER_AGENT

    monkeypatch.setenv("CRAWLER_USER_AGENT", "CartIQCrawler/2.0")
    monkeypatch.setenv("CRAWLER_CONTACT_URL", "https://example.com/contact")
    async with public_session() as session:
        expected = "CartIQCrawler/2.0 +https://example.com/contact"
        assert crawler_user_agent() == expected
        assert session.headers["User-Agent"] == expected


@pytest.mark.asyncio
async def test_configured_user_agent_is_sent_on_outgoing_aiohttp_request(monkeypatch):
    from aiohttp.resolver import DefaultResolver
    from utils import safe_http

    monkeypatch.setenv("CRAWLER_USER_AGENT", "CartIQCrawler/2.0")
    monkeypatch.setenv("CRAWLER_CONTACT_URL", "https://example.com/contact")
    monkeypatch.setattr(safe_http, "PublicResolver", DefaultResolver)

    async def allow_local_request(session, ctx, params):
        return None

    monkeypatch.setattr(safe_http, "_on_request_start", allow_local_request)
    seen = {}
    app = web.Application()

    async def handler(request):
        seen["user_agent"] = request.headers.get("User-Agent")
        return web.Response(text="ok")

    app.router.add_get("/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with public_session() as session:
            async with session.get(f"http://127.0.0.1:{port}/") as response:
                assert response.status == 200
        assert seen["user_agent"] == "CartIQCrawler/2.0 +https://example.com/contact"
    finally:
        await runner.cleanup()
