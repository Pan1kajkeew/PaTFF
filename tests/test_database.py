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
            "consent_events",
            "audit_logs",
            "interest_profiles",
            "discovery_sources",
        }.issubset(set(table_names))
        assert revision == "0008_discovery_sources"
        assert foreign_keys_enabled == 1

        async with engine.connect() as connection:
            community_columns = await connection.run_sync(
                lambda sync_connection: {
                    column["name"]
                    for column in inspect(sync_connection).get_columns("communities")
                }
            )
        assert {
            "source_reference",
            "verification_status",
            "verification_evidence_url",
            "last_verified_at",
            "updated_at",
        }.issubset(community_columns)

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
            "consent_events",
            "audit_logs",
            "interest_profiles",
            "discovery_sources",
        }.intersection(tables_after_downgrade)

        await initialize_database(engine)
        async with engine.connect() as connection:
            restored_revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
        assert restored_revision == "0008_discovery_sources"
    finally:
        await engine.dispose()



@pytest.mark.asyncio
async def test_community_provenance_migration_preserves_existing_catalog_rows(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'legacy_catalog.db'}"
    engine = build_engine(database_url)
    try:
        config = _migration_config(database_url)
        await asyncio.to_thread(command.upgrade, config, "0001_initial")

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO communities "
                    "(title, public_url, community_type, source, created_at) "
                    "VALUES (:title, :public_url, :community_type, :source, :created_at)"
                ),
                {
                    "title": "Existing public community",
                    "public_url": "https://t.me/existingcommunity",
                    "community_type": "channel",
                    "source": "manual",
                    "created_at": "2026-12-01 10:00:00",
                },
            )

        await initialize_database(engine)

        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT title, public_url, verification_status, "
                        "source_reference, verification_evidence_url, updated_at, created_at "
                        "FROM communities"
                    )
                )
            ).mappings().one()

        assert row["title"] == "Existing public community"
        assert row["public_url"] == "https://t.me/existingcommunity"
        assert row["verification_status"] == "pending"
        assert row["updated_at"] == row["created_at"]
        assert row["source_reference"] is None
        assert row["verification_evidence_url"] is None
        assert row["updated_at"] == row["created_at"]
    finally:
        await engine.dispose()
