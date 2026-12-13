"""Admin-facing public community catalog command tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.handlers.admin import (
    community_add_handler,
    community_list_handler,
    community_verify_handler,
)
from app.models import AuditLog, Community
from app.services.communities import create_community


@pytest.fixture
async def catalog_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'admin_catalog.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


def make_message(actor_id: int = 7001):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=actor_id),
        answer=AsyncMock(),
    )


@pytest.mark.asyncio
async def test_admin_add_creates_pending_public_record_and_atomic_audit_event(
    catalog_engine,
) -> None:
    message = make_message()
    command = SimpleNamespace(
        args=(
            "channel | @publicnewsroom | <script>alert(1)</script> | news | ru | "
            "Public channel description"
        )
    )

    await community_add_handler(message, command, catalog_engine)

    response = message.answer.await_args.args[0]
    assert "Community added for review." in response
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response
    assert "<script>" not in response

    factory = async_sessionmaker(catalog_engine, expire_on_commit=False)
    async with factory() as session:
        community = await session.scalar(select(Community))
        audit_event = await session.scalar(select(AuditLog))

    assert community is not None
    assert community.public_url == "https://t.me/publicnewsroom"
    assert community.verification_status == "pending"
    assert community.title == "<script>alert(1)</script>"
    assert audit_event is not None
    assert audit_event.actor_telegram_id == 7001
    assert audit_event.action == "community.created"
    assert audit_event.object_id == str(community.id)


@pytest.mark.asyncio
async def test_admin_add_rejects_private_invite_and_writes_no_record_or_audit(
    catalog_engine,
) -> None:
    message = make_message()
    command = SimpleNamespace(
        args="channel | https://t.me/+privateInviteHash | Private invite | | |"
    )

    await community_add_handler(message, command, catalog_engine)

    assert "Cannot add community:" in message.answer.await_args.args[0]
    factory = async_sessionmaker(catalog_engine, expire_on_commit=False)
    async with factory() as session:
        communities = list((await session.scalars(select(Community))).all())
        audit_events = list((await session.scalars(select(AuditLog))).all())

    assert communities == []
    assert audit_events == []


@pytest.mark.asyncio
async def test_admin_list_escapes_catalog_titles(catalog_engine) -> None:
    factory = async_sessionmaker(catalog_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            await create_community(
                session,
                title="<img src=x onerror=alert(1)>",
                public_url="@safecatalog",
                community_type="channel",
            )

    message = make_message()
    await community_list_handler(message, SimpleNamespace(args="pending"), catalog_engine)

    response = message.answer.await_args.args[0]
    assert "&lt;img src=x onerror=alert(1)&gt;" in response
    assert "<img src=x" not in response
    assert "https://t.me/safecatalog" in response


@pytest.mark.asyncio
async def test_admin_verify_updates_status_and_audits_only_successful_transition(
    catalog_engine,
) -> None:
    factory = async_sessionmaker(catalog_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            community = await create_community(
                session,
                title="Verification target",
                public_url="@verifiedtarget",
                community_type="group",
            )
            community_id = community.id

    message = make_message(actor_id=8002)
    command = SimpleNamespace(
        args=f"{community_id} verified https://directory.example/verification-proof"
    )
    await community_verify_handler(message, command, catalog_engine)

    assert "verification status: verified" in message.answer.await_args.args[0]

    async with factory() as session:
        community = await session.get(Community, community_id)
        events = list(
            (
                await session.scalars(
                    select(AuditLog).order_by(AuditLog.id.asc())
                )
            ).all()
        )

    assert community is not None
    assert community.verification_status == "verified"
    assert len(events) == 1
    assert events[0].actor_telegram_id == 8002
    assert events[0].action == "community.verification.pending.verified"

    invalid_message = make_message(actor_id=8002)
    invalid_command = SimpleNamespace(
        args=f"{community_id} rejected https://directory.example/rejection-proof"
    )
    await community_verify_handler(invalid_message, invalid_command, catalog_engine)

    assert "Verification rejected:" in invalid_message.answer.await_args.args[0]
    async with factory() as session:
        unchanged = await session.get(Community, community_id)
        events_after_invalid = list((await session.scalars(select(AuditLog))).all())

    assert unchanged is not None
    assert unchanged.verification_status == "verified"
    assert len(events_after_invalid) == 1


@pytest.mark.asyncio
async def test_admin_list_caps_long_html_output_to_telegram_safe_size(catalog_engine) -> None:
    factory = async_sessionmaker(catalog_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            for index in range(10):
                await create_community(
                    session,
                    title="<" * 255,
                    public_url=f"https://t.me/longcatalog{index}",
                    community_type="channel",
                )

    message = make_message()
    await community_list_handler(message, SimpleNamespace(args="pending"), catalog_engine)

    response = message.answer.await_args.args[0]
    assert len(response) <= 4096
    assert "Further records omitted" in response
