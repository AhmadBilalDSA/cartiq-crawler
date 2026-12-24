import pytest

from services import sync_domains


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "Sitemap: https://x.test/a.xml\nSitemap: https://x.test/b.xml",
            ["https://x.test/a.xml", "https://x.test/b.xml"],
        ),
        ("  sitemap: https://x.test/a.xml  ", ["https://x.test/a.xml"]),
        (
            "SITEMAP: https://x.test/a.xml\nSitemap: https://x.test/a.xml",
            ["https://x.test/a.xml"],
        ),
        ("Sitemap: \nUser-agent: *\nDisallow: /private", []),
        ("# Sitemap: https://x.test/ignored.xml\n", []),
    ],
)
def test_sitemaps_from_robots(text, expected):
    assert sync_domains.sitemaps_from_robots(text) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "robots, expected",
    [
        (
            "  Sitemap: https://seed.test/a.xml\nSitemap: https://seed.test/b.xml\nSitemap: https://seed.test/a.xml",
            ["https://seed.test/a.xml", "https://seed.test/b.xml"],
        ),
        ("User-agent: *\nDisallow: /private", ["https://seed.test/sitemap.xml"]),
    ],
)
async def test_sync_seeds_each_sitemap_or_falls_back(
    tmp_path, monkeypatch, robots, expected
):
    import json
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from models.base import Base
    from models.crawl import URL, URLType

    folder = tmp_path / "fixtures" / "domains"
    folder.mkdir(parents=True)
    (folder / "seed.json").write_text(
        json.dumps(
            {
                "domain": "seed.test",
                "settings": {
                    "rate_limit_type": "MINUTE",
                    "rate_limit_value": 10,
                    "sitemap_frequency": 3600,
                    "page_frequency": 3600,
                },
            }
        )
    )
    monkeypatch.chdir(tmp_path)
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(sync_domains, "AsyncSessionLocal", sessions)

    @asynccontextmanager
    async def response(url):
        assert url == "https://seed.test/robots.txt"
        yield SimpleNamespace(status=200, text=AsyncMock(return_value=robots))

    @asynccontextmanager
    async def public_session():
        yield SimpleNamespace(get=response)

    monkeypatch.setattr(sync_domains, "public_session", public_session)
    try:
        await sync_domains.sync_domains()
        async with sessions() as session:
            rows = (await session.execute(select(URL).order_by(URL.id))).scalars().all()
        assert [row.url for row in rows] == expected
        assert all(row.url_type == URLType.SITEMAP for row in rows)
    finally:
        await engine.dispose()
