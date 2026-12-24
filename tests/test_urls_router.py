import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import get_db
from models.base import Base
from models.crawl import URL, URLType
from models.domain import Domain
from routers.urls import router


@pytest_asyncio.fixture
async def listing():
    engine = create_async_engine("sqlite+aiosqlite://")

    @event.listens_for(engine.sync_engine, "connect")
    def reverse_unordered(connection, record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA reverse_unordered_selects = ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        populated = Domain(domain="example.com", slug="example-com")
        empty = Domain(domain="empty.test", slug="empty-test")
        session.add_all([populated, empty])
        await session.flush()
        session.add_all(
            [
                URL(
                    id=number,
                    url=f"https://example.com/{number}",
                    url_hash=f"hash-{number}",
                    url_type=URLType.PAGE,
                    domain_id=populated.id,
                )
                for number in (5, 1, 4, 2, 3)
            ]
        )
        await session.commit()
    app = FastAPI()
    app.include_router(router)

    async def override_db():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, populated.id, empty.id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_unknown_domain_is_distinct_from_empty_domain(listing):
    client, _, empty_id = listing
    response = await client.get(f"/urls/{empty_id}")
    assert response.status_code == 200
    assert response.json() == []
    response = await client.get("/urls/99999999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Domain not found"


@pytest.mark.asyncio
async def test_existing_domain_past_last_page_is_empty(listing):
    client, domain_id, _ = listing
    response = await client.get(f"/urls/{domain_id}?skip=5")
    assert response.status_code == 200
    assert response.json() == []
    response = await client.get(f"/urls/{domain_id}")
    assert response.status_code == 200
    assert len(response.json()) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("domain_scoped", [False, True])
async def test_url_pages_have_stable_id_order(listing, domain_scoped):
    client, domain_id, _ = listing
    path = f"/urls/{domain_id}" if domain_scoped else "/urls/"
    ids = []
    for skip in (0, 2, 4):
        response = await client.get(path, params={"skip": skip, "limit": 2})
        assert response.status_code == 200
        ids.extend(row["id"] for row in response.json())
    assert ids == [1, 2, 3, 4, 5]
