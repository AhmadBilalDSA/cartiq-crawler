import pytest
from sqlalchemy import event, select

import database
from database import AsyncSessionLocal
from models.crawl import URL, URLType
from worker.functions.parse_sitemap import parse_sitemap

URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/p/1</loc></url>
  <url><loc>https://example.com/p/2</loc></url>
  <url><loc>https://example.com/p/2</loc></url>
</urlset>"""

INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.com/sitemap-products.xml</loc></sitemap>
</sitemapindex>"""


async def stored(prefix):
    async with AsyncSessionLocal() as db:
        rows = await db.execute(select(URL).where(URL.url.startswith(prefix)))
        return rows.scalars().all()


@pytest.mark.asyncio
async def test_urlset_pages_are_stored_once():
    result = await parse_sitemap(URLSET, domain_id=1)
    assert result["status"] == "success"
    assert result["urls_found"] == 3
    assert result["urls_new"] == 2
    rows = await stored("https://example.com/p/")
    assert sorted(r.url for r in rows) == ["https://example.com/p/1", "https://example.com/p/2"]
    assert all(r.url_type == URLType.PAGE for r in rows)

    second = await parse_sitemap(URLSET, domain_id=1)
    assert second["urls_new"] == 0
    assert len(await stored("https://example.com/p/")) == 2


URLSET_THREE = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/three/1</loc></url>
  <url><loc>https://example.com/three/2</loc></url>
  <url><loc>https://example.com/three/3</loc></url>
</urlset>"""

URLSET_REPEATED_LOC = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/repeat/1</loc></url>
  <url><loc>https://example.com/repeat/1</loc></url>
</urlset>"""


@pytest.mark.asyncio
async def test_urls_new_reports_only_inserted_rows():
    first = await parse_sitemap(URLSET_THREE, domain_id=1)
    assert first["urls_found"] == 3
    assert first["urls_new"] == 3

    second = await parse_sitemap(URLSET_THREE, domain_id=1)
    assert second["urls_found"] == 3
    assert second["urls_new"] == 0


@pytest.mark.asyncio
async def test_repeated_loc_in_one_sitemap_counts_as_one_new_url():
    result = await parse_sitemap(URLSET_REPEATED_LOC, domain_id=1)
    assert result["urls_found"] == 2
    assert result["urls_new"] == 1
    assert len(await stored("https://example.com/repeat/")) == 1


BATCHED_URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
""" + "\n".join(
    f"  <url><loc>https://example.com/batched/{number}</loc></url>" for number in range(501)
) + """
</urlset>"""


@pytest.mark.asyncio
async def test_existing_url_lookup_is_batched():
    selects = []

    def record_select(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT") and "FROM urls" in statement:
            selects.append(statement)

    event.listen(database.engine.sync_engine, "before_cursor_execute", record_select)
    try:
        result = await parse_sitemap(BATCHED_URLSET, domain_id=1)
    finally:
        event.remove(database.engine.sync_engine, "before_cursor_execute", record_select)

    assert result["status"] == "success"
    assert result["urls_found"] == 501
    assert result["urls_new"] == 501
    assert len(selects) == 2
    assert len(await stored("https://example.com/batched/")) == 501


@pytest.mark.asyncio
async def test_sitemap_index_yields_sitemaps():
    result = await parse_sitemap(INDEX, domain_id=1)
    assert result["status"] == "success"
    [row] = await stored("https://example.com/sitemap-")
    assert row.url_type == URLType.SITEMAP


@pytest.mark.asyncio
async def test_malformed_xml_is_an_error_not_an_exception():
    result = await parse_sitemap("<urlset><url>", domain_id=1)
    assert result["status"] == "error"

URLSET_MISSING_LOC = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>  https://example.com/skip-url/1  </loc></url>
  <url><lastmod>2026-01-01</lastmod></url>
  <url><loc>https://example.com/skip-url/2</loc></url>
</urlset>"""

@pytest.mark.asyncio
async def test_urlset_skips_missing_loc():
  result = await parse_sitemap(URLSET_MISSING_LOC, domain_id=1)
  assert result["status"] == "success"
  assert result["urls_found"] == 2
  assert result["urls_skipped"] == 1
  rows = await stored("https://example.com/skip-url/")
  assert sorted(r.url for r in rows) == ["https://example.com/skip-url/1", "https://example.com/skip-url/2"]

INDEX_BLANK_LOC = """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>   </loc></sitemap>
  <sitemap><loc>https://example.com/skip-index/s1.xml</loc></sitemap>
</sitemapindex>"""


@pytest.mark.asyncio
async def test_sitemap_index_skips_blank_loc():
    result = await parse_sitemap(INDEX_BLANK_LOC, domain_id=1)
    assert result["status"] == "success"
    assert result["urls_found"] == 1
    assert result["urls_skipped"] == 1
    [row] = await stored("https://example.com/skip-index/")
    assert row.url == "https://example.com/skip-index/s1.xml"
    assert row.url_type == URLType.SITEMAP