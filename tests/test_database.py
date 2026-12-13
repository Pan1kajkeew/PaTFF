import pytest
from sqlalchemy import inspect, text

from app.db import build_engine, initialize_database


@pytest.mark.asyncio
async def test_database_initialization_applies_alembic_migrations(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'audience_manager.db'}"
    engine = build_engine(database_url)
    try:
        await initialize_database(engine)

        async with engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )
            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )

        assert {
            "alembic_version",
            "communities",
            "campaigns",
            "invite_links",
            "consent_records",
            "audit_logs",
        }.issubset(set(table_names))
        assert revision == "0001_initial"
    finally:
        await engine.dispose()
