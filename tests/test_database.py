import asyncio

import pytest
from alembic import command
from sqlalchemy import inspect, text

from app.db import _migration_config, build_engine, initialize_database


@pytest.mark.asyncio
async def test_database_initialization_applies_and_reapplies_migrations(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'audience_manager.db'}"
    engine = build_engine(database_url)
    try:
        await initialize_database(engine)
        await initialize_database(engine)

        async with engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )
            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            foreign_keys_enabled = await connection.scalar(text("PRAGMA foreign_keys"))

        assert {
            "alembic_version",
            "communities",
            "campaigns",
            "invite_links",
            "consent_records",
            "audit_logs",
        }.issubset(set(table_names))
        assert revision == "0001_initial"
        assert foreign_keys_enabled == 1

        config = _migration_config(database_url)
        await asyncio.to_thread(command.downgrade, config, "base")

        async with engine.connect() as connection:
            tables_after_downgrade = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )

        assert not {
            "communities",
            "campaigns",
            "invite_links",
            "consent_records",
            "audit_logs",
        }.intersection(tables_after_downgrade)

        await initialize_database(engine)
        async with engine.connect() as connection:
            restored_revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
        assert restored_revision == "0001_initial"
    finally:
        await engine.dispose()
