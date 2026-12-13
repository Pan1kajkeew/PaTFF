import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from app.db import _migration_config, build_engine, initialize_database


@pytest.mark.asyncio
async def test_campaign_lifecycle_migration_preserves_existing_draft_rows(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'legacy_campaigns.db'}"
    engine = build_engine(database_url)
    try:
        config = _migration_config(database_url)
        await asyncio.to_thread(command.upgrade, config, "0003_consent_event_ledger")

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO campaigns (name, target_chat_id, status, created_at) "
                    "VALUES (:name, :target_chat_id, :status, :created_at)"
                ),
                {
                    "name": "Legacy draft",
                    "target_chat_id": -1001234567890,
                    "status": "draft",
                    "created_at": "2026-12-01 10:00:00",
                },
            )

        await initialize_database(engine)

        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT name, target_chat_id, status, destination_verified_at, "
                        "destination_verified_by_telegram_id, updated_at, created_at "
                        "FROM campaigns"
                    )
                )
            ).mappings().one()
            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )

        assert row["name"] == "Legacy draft"
        assert row["target_chat_id"] == -1001234567890
        assert row["status"] == "draft"
        assert row["destination_verified_at"] is None
        assert row["destination_verified_by_telegram_id"] is None
        assert row["updated_at"] == row["created_at"]
        assert revision == "0004_campaign_lifecycle"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_campaign_lifecycle_migration_rejects_unverified_legacy_active_rows(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'unverified_campaigns.db'}"
    engine = build_engine(database_url)
    try:
        config = _migration_config(database_url)
        await asyncio.to_thread(command.upgrade, config, "0003_consent_event_ledger")

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO campaigns (name, target_chat_id, status, created_at) "
                    "VALUES (:name, :target_chat_id, :status, :created_at)"
                ),
                {
                    "name": "Legacy active without proof",
                    "target_chat_id": -1001234567890,
                    "status": "active",
                    "created_at": "2026-12-01 10:00:00",
                },
            )

        with pytest.raises(RuntimeError, match="active campaign without a permission proof"):
            await asyncio.to_thread(command.upgrade, config, "head")

        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT name, status FROM campaigns")
                )
            ).mappings().one()
            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            columns = await connection.run_sync(
                lambda sync_connection: {
                    column["name"]
                    for column in __import__("sqlalchemy").inspect(
                        sync_connection
                    ).get_columns("campaigns")
                }
            )

        assert row["name"] == "Legacy active without proof"
        assert row["status"] == "active"
        assert revision == "0003_consent_event_ledger"
        assert "destination_verified_at" not in columns
    finally:
        await engine.dispose()
