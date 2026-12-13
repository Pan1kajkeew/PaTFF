"""Async SQLAlchemy engine and Alembic migration bootstrap."""
import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


class Base(DeclarativeBase):
    """Declarative base shared by application models and Alembic."""


def build_engine(database_url: str) -> AsyncEngine:
    if database_url.startswith("sqlite"):
        database_path = database_url.split("///", maxsplit=1)[-1]
        if database_path and database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    return create_async_engine(database_url, pool_pre_ping=True)


def _migration_config(database_url: str) -> Config:
    project_root = Path(__file__).resolve().parents[1]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


async def initialize_database(engine: AsyncEngine) -> None:
    """Apply all committed Alembic migrations to the configured database."""
    database_url = engine.url.render_as_string(hide_password=False)
    config = _migration_config(database_url)
    await asyncio.to_thread(command.upgrade, config, "head")
