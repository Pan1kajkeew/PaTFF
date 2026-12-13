"""Consent ledger domain, migration and append-only guarantees."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import _migration_config, build_engine, initialize_database
from app.models import ConsentEvent
from app.services.consent import (
    CONSENT_EVENT_GRANTED,
    CONSENT_EVENT_REVOKED,
    CONSENT_NOTICE_VERSIONS,
    ConsentDomainError,
    grant_consent,
    has_active_consent,
    revoke_consent,
)


@pytest.fixture
async def consent_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'consent.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_grant_is_explicit_purpose_specific_and_idempotent(consent_engine) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            first = await grant_consent(
                session,
                telegram_user_id=1001,
                purpose="campaign_updates",
                notice_version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            )
            repeated = await grant_consent(
                session,
                telegram_user_id=1001,
                purpose="campaign_updates",
                notice_version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            )
            assert first.id == repeated.id

            assert await has_active_consent(
                session,
                telegram_user_id=1001,
                purpose="campaign_updates",
            )
            assert not await has_active_consent(
                session,
                telegram_user_id=1001,
                purpose="interest_segmentation",
            )

    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())

    assert len(events) == 1
    assert events[0].event_type == CONSENT_EVENT_GRANTED
    assert events[0].purpose == "campaign_updates"
    assert events[0].notice_version == "1.0"
    assert events[0].source == "telegram_bot"


@pytest.mark.asyncio
async def test_revoke_and_regrant_append_new_events_without_rewriting_history(
    consent_engine,
) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            grant = await grant_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
                notice_version="1.0",
            )

    async with factory() as session:
        async with session.begin():
            revoke = await revoke_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
            )
            repeated_revoke = await revoke_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
            )
            assert revoke is not None
            assert repeated_revoke is None
            assert revoke.id > grant.id
            assert not await has_active_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
            )

    async with factory() as session:
        async with session.begin():
            regrant = await grant_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
                notice_version="1.0",
            )
            assert regrant.id > revoke.id
            assert await has_active_consent(
                session,
                telegram_user_id=2002,
                purpose="interest_segmentation",
            )

    async with factory() as session:
        events = list(
            (
                await session.scalars(
                    select(ConsentEvent)
                    .where(ConsentEvent.telegram_user_id == 2002)
                    .order_by(ConsentEvent.id.asc())
                )
            ).all()
        )

    assert [event.event_type for event in events] == [
        CONSENT_EVENT_GRANTED,
        CONSENT_EVENT_REVOKED,
        CONSENT_EVENT_GRANTED,
    ]
    assert [event.id for event in events] == sorted(event.id for event in events)


@pytest.mark.asyncio
async def test_consent_rejects_unknown_purposes_invalid_users_and_stale_notice(
    consent_engine,
) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        invalid_requests = [
            {"telegram_user_id": 0, "purpose": "campaign_updates", "notice_version": "1.0"},
            {"telegram_user_id": -10, "purpose": "campaign_updates", "notice_version": "1.0"},
            {"telegram_user_id": True, "purpose": "campaign_updates", "notice_version": "1.0"},
            {"telegram_user_id": 1001, "purpose": "unknown", "notice_version": "1.0"},
            {"telegram_user_id": 1001, "purpose": "campaign_updates", "notice_version": "0.9"},
        ]
        for request in invalid_requests:
            with pytest.raises(ConsentDomainError):
                await grant_consent(session, **request)


@pytest.mark.asyncio
async def test_consent_event_is_rolled_back_with_caller_transaction(consent_engine) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        with pytest.raises(RuntimeError, match="rollback test"):
            async with session.begin():
                await grant_consent(
                    session,
                    telegram_user_id=3003,
                    purpose="campaign_updates",
                    notice_version="1.0",
                )
                raise RuntimeError("rollback test")

    async with factory() as session:
        assert not await has_active_consent(
            session,
            telegram_user_id=3003,
            purpose="campaign_updates",
        )


@pytest.mark.asyncio
async def test_database_rejects_consent_event_update_and_delete(consent_engine) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            event = await grant_consent(
                session,
                telegram_user_id=4004,
                purpose="campaign_updates",
                notice_version="1.0",
            )
            event_id = event.id

    with pytest.raises(DBAPIError, match="append-only"):
        async with consent_engine.begin() as connection:
            await connection.execute(
                text("UPDATE consent_events SET event_type = 'revoked' WHERE id = :id"),
                {"id": event_id},
            )

    with pytest.raises(DBAPIError, match="append-only"):
        async with consent_engine.begin() as connection:
            await connection.execute(
                text("DELETE FROM consent_events WHERE id = :id"),
                {"id": event_id},
            )

    async with factory() as session:
        current = await session.get(ConsentEvent, event_id)

    assert current is not None
    assert current.event_type == CONSENT_EVENT_GRANTED


@pytest.mark.asyncio
async def test_consent_ledger_migration_backfills_and_preserves_legacy_records(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'legacy_consent.db'}"
    engine = build_engine(database_url)
    config = _migration_config(database_url)
    try:
        await asyncio.to_thread(command.upgrade, config, "0002_community_provenance")
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO consent_records "
                    "(telegram_user_id, purpose, notice_version, consented_at, revoked_at) "
                    "VALUES (:user_id, :purpose, :version, :consented_at, :revoked_at)"
                ),
                [
                    {
                        "user_id": 5005,
                        "purpose": "campaign_updates",
                        "version": "1.0",
                        "consented_at": "2026-01-01 10:00:00",
                        "revoked_at": None,
                    },
                    {
                        "user_id": 6006,
                        "purpose": "interest_segmentation",
                        "version": "1.0",
                        "consented_at": "2026-01-01 10:00:00",
                        "revoked_at": "2026-01-02 10:00:00",
                    },
                ],
            )

        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT telegram_user_id, purpose, event_type, notice_version, source "
                        "FROM consent_events ORDER BY telegram_user_id, id"
                    )
                )
            ).mappings().all()
            legacy_count = await connection.scalar(
                text("SELECT count(*) FROM consent_records")
            )

        assert len(rows) == 3
        assert rows[0]["telegram_user_id"] == 5005
        assert rows[0]["event_type"] == CONSENT_EVENT_GRANTED
        assert rows[0]["source"] == "legacy_migration"
        assert rows[1]["telegram_user_id"] == 6006
        assert rows[1]["event_type"] == CONSENT_EVENT_GRANTED
        assert rows[2]["telegram_user_id"] == 6006
        assert rows[2]["event_type"] == CONSENT_EVENT_REVOKED
        assert legacy_count == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_database_enforces_supported_consent_purpose_and_positive_user_id(
    consent_engine,
) -> None:
    invalid_rows = [
        {
            "telegram_user_id": 7007,
            "purpose": "unknown_purpose",
            "event_type": "granted",
            "notice_version": "1.0",
            "source": "test",
            "occurred_at": "2026-12-13 12:00:00",
        },
        {
            "telegram_user_id": 0,
            "purpose": "campaign_updates",
            "event_type": "granted",
            "notice_version": "1.0",
            "source": "test",
            "occurred_at": "2026-12-13 12:00:00",
        },
    ]
    for row in invalid_rows:
        with pytest.raises(DBAPIError):
            async with consent_engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO consent_events "
                        "(telegram_user_id, purpose, event_type, notice_version, "
                        "source, occurred_at) "
                        "VALUES (:telegram_user_id, :purpose, :event_type, "
                        ":notice_version, :source, :occurred_at)"
                    ),
                    row,
                )


@pytest.mark.asyncio
async def test_consent_ledger_migration_refuses_invalid_legacy_rows_without_data_loss(
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'invalid_legacy_consent.db'}"
    engine = build_engine(database_url)
    config = _migration_config(database_url)
    try:
        await asyncio.to_thread(command.upgrade, config, "0002_community_provenance")
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO consent_records "
                    "(telegram_user_id, purpose, notice_version, consented_at, revoked_at) "
                    "VALUES (0, 'unknown_purpose', 'legacy', "
                    "'2026-01-01 10:00:00', NULL)"
                )
            )

        with pytest.raises(RuntimeError, match="legacy consent row"):
            await asyncio.to_thread(command.upgrade, config, "head")

        async with engine.connect() as connection:
            legacy_count = await connection.scalar(
                text("SELECT count(*) FROM consent_records")
            )
            version = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            table_names = await connection.run_sync(
                lambda sync_connection: set(
                    __import__("sqlalchemy").inspect(sync_connection).get_table_names()
                )
            )

        assert legacy_count == 1
        assert version == "0002_community_provenance"
        assert "consent_events" not in table_names
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_consent_ledger_downgrade_refuses_to_destroy_event_history(
    consent_engine,
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'consent.db'}"
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            await grant_consent(
                session,
                telegram_user_id=8008,
                purpose="campaign_updates",
                notice_version="1.0",
            )

    config = _migration_config(database_url)
    with pytest.raises(RuntimeError, match="Cannot safely downgrade"):
        await asyncio.to_thread(
            command.downgrade,
            config,
            "0002_community_provenance",
        )

    async with consent_engine.connect() as connection:
        count = await connection.scalar(text("SELECT count(*) FROM consent_events"))
        revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))

    assert count == 1
    assert revision == "0003_consent_event_ledger"
