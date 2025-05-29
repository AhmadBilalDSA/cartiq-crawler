from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import declarative_base
import os
from dotenv import load_dotenv
import json
from sqlalchemy import Column, Integer, String, Float, DateTime, func

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")

# Create async engine with connection pooling settings
engine = create_async_engine(
    DATABASE_URL,
    poolclass=NullPool,  # Disable SQLAlchemy pooling as asyncpg has its own pool
    echo=False,
    pool_pre_ping=True,  # Enable connection health checks
    connect_args={
        "command_timeout": 60,  # Command timeout in seconds
        "server_settings": {
            "idle_in_transaction_session_timeout": "60000",  # 60 seconds in milliseconds
        }
    } if "postgresql" in DATABASE_URL else {},
)

# Use async_sessionmaker instead of sessionmaker
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

Base = declarative_base()


async def get_db():
    session = AsyncSessionLocal()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close() 