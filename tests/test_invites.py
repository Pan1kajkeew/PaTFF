"""Service-level tests for the consent-first Telegram invite-link lifecycle."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.models import AuditLog, Campaign, InviteLink
from app.services.invites import (
    InviteLinkDomainError,
    create_campaign_invite_link,
    invite_link_status,
    list_campaign_invite_links,
    revoke_campaign_invite_link,
    revoke_open_campaign_invite_links,
)


@pytest.fixture
async def invite_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'invite_links.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


async def create_active_campaign(engine) -> int:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Opt-in campaign",
                target_chat_id=-1001234567890,
                status="active",
                destination_verified_at=datetime.now(UTC),
                destination_verified_by_telegram_id=101,
            )
            session.add(campaign)
            await session.flush()
            return campaign.id


def make_bot(*, links=None, revoke_results=None):
    actor = SimpleNamespace(status="administrator")
    bot_member = SimpleNamespace(status="administrator", can_invite_users=True)
    return SimpleNamespace(
        id=500,
        get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup")),
        get_chat_member=AsyncMock(side_effect=[actor, bot_member] * 20),
        create_chat_invite_link=AsyncMock(
            side_effect=list(links or [
                SimpleNamespace(
                    invite_link="https://t.me/+test-link",
                    creates_join_request=True,
                    expire_date=datetime.now(UTC) + timedelta(hours=72),
                )
            ])
        ),
        revoke_chat_invite_link=AsyncMock(
            side_effect=list(revoke_results or [
                SimpleNamespace(is_revoked=True)
            ])
        ),
        send_message=AsyncMock(),
    )


@pytest.mark.asyncio
async def test_create_invite_link_persists_remote_link_and_audit_event(invite_engine):
    campaign_id = await create_active_campaign(invite_engine)
    bot = make_bot()
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)

    link = await create_campaign_invite_link(
        bot,
        factory,
        campaign_id=campaign_id,
        actor_telegram_id=101,
        name="Spring opt-in",
        expires_in_hours=48,
        creates_join_request=True,
    )

    assert link.invite_url == "https://t.me/+test-link"
    assert link.name == "Spring opt-in"
    assert link.creates_join_request is True
    assert link.created_by_telegram_id == 101
    assert bot.create_chat_invite_link.await_count == 1
    assert bot.send_message.await_count == 0

    async with factory() as session:
        stored = await session.get(InviteLink, link.id)
        audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "campaign.invite_link.created",
                AuditLog.object_id == str(link.id),
            )
        )
    assert stored is not None
    assert audit is not None
    assert audit.actor_telegram_id == 101


@pytest.mark.asyncio
async def test_create_invite_link_rejects_non_active_campaign_without_telegram_call(
    invite_engine,
):
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Draft",
                target_chat_id=-1001234567890,
                status="draft",
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id

    bot = make_bot()
    with pytest.raises(InviteLinkDomainError, match="active campaign"):
        await create_campaign_invite_link(
            bot,
            factory,
            campaign_id=campaign_id,
            actor_telegram_id=101,
            name="Not allowed",
        )
    bot.create_chat_invite_link.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "expiry", "join_request"),
    [
        ("", 72, True),
        ("x" * 33, 72, True),
        ("valid", 0, True),
        ("valid", 8761, True),
        ("valid", True, True),
        ("valid", 72, 1),
    ],
)
async def test_create_invite_link_rejects_invalid_options(
    invite_engine, name, expiry, join_request
):
    campaign_id = await create_active_campaign(invite_engine)
    bot = make_bot()
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)

    with pytest.raises(InviteLinkDomainError):
        await create_campaign_invite_link(
            bot,
            factory,
            campaign_id=campaign_id,
            actor_telegram_id=101,
            name=name,
            expires_in_hours=expiry,
            creates_join_request=join_request,
        )
    bot.create_chat_invite_link.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_invite_link_compensates_when_database_rejects_duplicate_url(
    invite_engine,
):
    campaign_id = await create_active_campaign(invite_engine)
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    first_bot = make_bot()
    await create_campaign_invite_link(
        first_bot,
        factory,
        campaign_id=campaign_id,
        actor_telegram_id=101,
        name="First",
    )

    duplicate = SimpleNamespace(
        invite_link="https://t.me/+test-link",
        creates_join_request=True,
        expire_date=datetime.now(UTC) + timedelta(hours=72),
    )
    bot = make_bot(
        links=[duplicate],
        revoke_results=[SimpleNamespace(is_revoked=False)],
    )
    with pytest.raises(InviteLinkDomainError, match="revocation could not be confirmed"):
        await create_campaign_invite_link(
            bot,
            factory,
            campaign_id=campaign_id,
            actor_telegram_id=101,
            name="Duplicate",
        )
    bot.revoke_chat_invite_link.assert_awaited_once()


@pytest.mark.asyncio
async def test_revoke_invite_link_persists_revocation_and_audit(invite_engine):
    campaign_id = await create_active_campaign(invite_engine)
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            link = InviteLink(
                campaign_id=campaign_id,
                invite_url="https://t.me/+revoke-me",
                name="Revoke me",
                creates_join_request=True,
                expire_at=datetime.now(UTC) + timedelta(hours=24),
                created_by_telegram_id=101,
            )
            session.add(link)
            await session.flush()
            link_id = link.id

    bot = make_bot()
    result = await revoke_campaign_invite_link(
        bot,
        factory,
        invite_link_id=link_id,
        actor_telegram_id=101,
    )

    assert result.status == "revoked"
    assert result.revoked_at is not None
    bot.revoke_chat_invite_link.assert_awaited_once()

    async with factory() as session:
        stored = await session.get(InviteLink, link_id)
        audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "campaign.invite_link.revoked",
                AuditLog.object_id == str(link_id),
            )
        )
    assert stored is not None
    assert stored.revoked_at is not None
    assert audit is not None


@pytest.mark.asyncio
async def test_expired_invite_link_is_not_sent_to_telegram_for_revocation(invite_engine):
    campaign_id = await create_active_campaign(invite_engine)
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            link = InviteLink(
                campaign_id=campaign_id,
                invite_url="https://t.me/+expired",
                name="Expired",
                expire_at=datetime.now(UTC) - timedelta(hours=1),
            )
            session.add(link)
            await session.flush()
            link_id = link.id

    bot = make_bot()
    result = await revoke_campaign_invite_link(
        bot,
        factory,
        invite_link_id=link_id,
        actor_telegram_id=101,
    )
    assert result.status == "expired"
    bot.revoke_chat_invite_link.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoke_open_campaign_invite_links_revokes_only_usable_links(invite_engine):
    campaign_id = await create_active_campaign(invite_engine)
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            session.add_all(
                [
                    InviteLink(
                        campaign_id=campaign_id,
                        invite_url=f"https://t.me/+open-{index}",
                        name=f"Open {index}",
                        expire_at=datetime.now(UTC) + timedelta(hours=24),
                        created_by_telegram_id=101,
                    )
                    for index in range(2)
                ]
                + [
                    InviteLink(
                        campaign_id=campaign_id,
                        invite_url="https://t.me/+old",
                        name="Expired",
                        expire_at=datetime.now(UTC) - timedelta(hours=1),
                    )
                ]
            )

    bot = make_bot(
        revoke_results=[
            SimpleNamespace(is_revoked=True),
            SimpleNamespace(is_revoked=True),
        ]
    )
    revoked = await revoke_open_campaign_invite_links(
        bot,
        factory,
        campaign_id=campaign_id,
        actor_telegram_id=101,
    )

    assert revoked == 2
    assert bot.revoke_chat_invite_link.await_count == 2
    async with factory() as session:
        links = list((await session.scalars(select(InviteLink))).all())
    assert sum(link.revoked_at is not None for link in links) == 2
    assert sum(invite_link_status(link) == "expired" for link in links) == 1


def test_invite_link_status_prioritizes_revocation_over_expiry():
    now = datetime.now(UTC)
    revoked = SimpleNamespace(
        revoked_at=now,
        expire_at=now - timedelta(hours=1),
    )
    expired = SimpleNamespace(
        revoked_at=None,
        expire_at=now - timedelta(hours=1),
    )
    active = SimpleNamespace(
        revoked_at=None,
        expire_at=now + timedelta(hours=1),
    )

    assert invite_link_status(revoked, now=now) == "revoked"
    assert invite_link_status(expired, now=now) == "expired"
    assert invite_link_status(active, now=now) == "active"


@pytest.mark.asyncio
async def test_list_invite_links_is_campaign_scoped_and_validates_pagination(invite_engine):
    first_campaign = await create_active_campaign(invite_engine)
    factory = async_sessionmaker(invite_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            other = Campaign(
                name="Other",
                target_chat_id=-1001234567891,
                status="draft",
            )
            session.add(other)
            await session.flush()
            other_id = other.id
            session.add_all(
                [
                    InviteLink(
                        campaign_id=first_campaign,
                        invite_url="https://t.me/+first",
                        name="First",
                    ),
                    InviteLink(
                        campaign_id=first_campaign,
                        invite_url="https://t.me/+second",
                        name="Second",
                    ),
                    InviteLink(
                        campaign_id=other_id,
                        invite_url="https://t.me/+other",
                        name="Other",
                    ),
                ]
            )

    async with factory() as session:
        page = await list_campaign_invite_links(
            session,
            campaign_id=first_campaign,
            limit=1,
            offset=0,
        )
        assert len(page) == 1
        with pytest.raises(InviteLinkDomainError):
            await list_campaign_invite_links(session, campaign_id=first_campaign, limit=0)
        with pytest.raises(InviteLinkDomainError):
            await list_campaign_invite_links(session, campaign_id=first_campaign, offset=-1)
