from logging.config import fileConfig
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context
import os
import sys
from dotenv import load_dotenv

# Add the parent directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

# Load environment variables from .env
load_dotenv()

# Import your models and config
from models.base import Base
from models.domain import Domain, DomainRateLimit, DomainSettings
from models.crawl import URL, CrawlLog, ParserLog

DATABASE_URL = os.getenv("DATABASE_URL")

# this is the Alembic Config object
config = context.config

# Override sqlalchemy.url with value from environment
config.set_main_option("sqlalchemy.url", DATABASE_URL)

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Add your model's MetaData object here for 'autogenerate' support
target_metadata = Base.metadata

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section, {})
    
    # Modify URL handling
    url = configuration.get("sqlalchemy.url")
    if url and "aiosqlite" in url:
        url = url.replace("sqlite+aiosqlite://", "sqlite://")
        configuration["sqlalchemy.url"] = url
    
    if url and "postgresql" in url:
        url = url.replace("postgresql+asyncpg://", "postgresql://")
        configuration["sqlalchemy.url"] = url
    
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, 
            target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
