import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from database import get_db
from routers.monitoring import router


app = FastAPI()
app.include_router(router)


class HealthyDatabase:
    async def execute(self, statement):
        return None


class UnhealthyDatabase:
    async def execute(self, statement):
        raise RuntimeError("database unavailable")


@pytest.fixture
def client():
    async def override_db():
        return HealthyDatabase()

    app.dependency_overrides[get_db] = override_db
    app.state.startup_complete = True
    test_client = TestClient(app)
    yield test_client
    test_client.close()
    app.dependency_overrides.clear()
    app.state.startup_complete = False


def test_live_returns_200(client):
    response = client.get("/monitoring/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_ready_returns_200_when_database_is_healthy(client):
    response = client.get("/monitoring/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_returns_503_before_startup(client):
    app.state.startup_complete = False

    response = client.get("/monitoring/ready")

    assert response.status_code == 503
    assert response.json()["failed_check"] == "startup"


def test_ready_returns_503_when_database_fails(client):
    async def override_db():
        return UnhealthyDatabase()

    app.dependency_overrides[get_db] = override_db

    response = client.get("/monitoring/ready")

    assert response.status_code == 503
    assert response.json()["failed_check"] == "database"


def test_health_returns_503_when_database_fails(client):
    async def override_db():
        return UnhealthyDatabase()

    app.dependency_overrides[get_db] = override_db

    response = client.get("/monitoring/health")

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"
