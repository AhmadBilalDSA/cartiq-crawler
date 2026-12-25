import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import get_db
from models.base import Base
from models.domain import Domain, DomainSettings, RateLimitType
from routers.domain import router


@pytest_asyncio.fixture
async def domain_api():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        with_settings = Domain(domain="with-settings.test", slug="with-settings-test")
        without_settings = Domain(domain="without-settings.test", slug="without-settings-test")
        session.add_all([with_settings, without_settings])
        await session.flush()
        session.add(
            DomainSettings(
                domain_id=with_settings.id,
                sitemap_frequency=3600,
                page_frequency=60,
                rate_limit_type=RateLimitType.MINUTE,
                rate_limit_value=10,
            )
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
            yield client
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_domain_details_includes_settings(domain_api):
    response = await domain_api.get("/domain/with-settings.test")
    assert response.status_code == 200
    payload = response.json()
    assert payload["domain"] == "with-settings.test"
    assert payload["settings"]["rate_limit_type"] == "minute"
    assert payload["settings"]["rate_limit_value"] == 10


@pytest.mark.asyncio
async def test_domain_details_without_settings_is_null(domain_api):
    response = await domain_api.get("/domain/without-settings.test")
    assert response.status_code == 200
    payload = response.json()
    assert payload["domain"] == "without-settings.test"
    assert payload["settings"] is None


@pytest.mark.asyncio
async def test_unknown_domain_returns_404(domain_api):
    response = await domain_api.get("/domain/unknown.example")
    assert response.status_code == 404
    assert response.json()["detail"] == "Domain not found"
