import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway SQLite database before any app module reads DATABASE_URL.
_DB_DIR = tempfile.mkdtemp(prefix="crawler-tests-")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_DIR}/crawl.db"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


@pytest.fixture(scope="session", autouse=True)
def _schema():
    import database
    import models.crawl  # noqa: F401  (registers tables)
    import models.domain  # noqa: F401
    from models.base import Base

    async def create():
        async with database.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(create())
