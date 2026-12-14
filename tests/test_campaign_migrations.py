import asyncio

import pytest
from alembic import command
from sqlalchemy import inspect, text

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
        assert revision == "0007_user_declared_interests"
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
                    for column in inspect(sync_connection).get_columns("campaigns")
                }
            )

        assert row["name"] == "Legacy active without proof"
        assert row["status"] == "active"
        assert revision == "0003_consent_event_ledger"
        assert "destination_verified_at" not in columns
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_invite_link_migration_preserves_legacy_rows_and_protects_creator_attribution(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'legacy_invites.db'}"
    engine = build_engine(database_url)
    try:
        config = _migration_config(database_url)
        await asyncio.to_thread(command.upgrade, config, "0004_campaign_lifecycle")

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO campaigns "
                    "(name, target_chat_id, status, destination_verified_at, "
                    "destination_verified_by_telegram_id, updated_at, created_at) "
                    "VALUES (:name, :target, 'draft', NULL, NULL, :created, :created)"
                ),
                {
                    "name": "Legacy invite campaign",
                    "target": -1001234567890,
                    "created": "2026-12-01 10:00:00",
                },
            )
            await connection.execute(
                text(
                    "INSERT INTO invite_links "
                    "(campaign_id, invite_url, name, creates_join_request, "
                    "expire_at, revoked_at, created_at) "
                    "VALUES (1, :url, :name, 1, NULL, NULL, :created)"
                ),
                {
                    "url": "https://t.me/+legacy",
                    "name": "Legacy link",
                    "created": "2026-12-01 10:00:00",
                },
            )

        await asyncio.to_thread(command.upgrade, config, "head")

        async with engine.connect() as connection:
            legacy = (
                await connection.execute(
                    text(
                        "SELECT created_by_telegram_id FROM invite_links "
                        "WHERE invite_url = 'https://t.me/+legacy'"
                    )
                )
            ).scalar_one()
            indexes = await connection.run_sync(
                lambda sync_connection: {
                    item["name"]
                    for item in inspect(sync_connection).get_indexes("invite_links")
                }
            )
        assert legacy is None
        assert "ix_invite_links_campaign_created_at" in indexes

        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO invite_links "
                    "(campaign_id, invite_url, name, creates_join_request, "
                    "expire_at, revoked_at, created_by_telegram_id, created_at) "
                    "VALUES (1, 'https://t.me/+owned', 'Owned', 1, NULL, NULL, 101, :created)"
                ),
                {"created": "2026-12-01 11:00:00"},
            )

        with pytest.raises(RuntimeError, match="owned invite links"):
            await asyncio.to_thread(command.downgrade, config, "0004_campaign_lifecycle")

        async with engine.connect() as connection:
            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            owned_creator = await connection.scalar(
                text(
                    "SELECT created_by_telegram_id FROM invite_links "
                    "WHERE invite_url = 'https://t.me/+owned'"
                )
            )
        assert revision == "0006_campaign_cleanup_states"
        assert owned_creator == 101
    finally:
        await engine.dispose()
