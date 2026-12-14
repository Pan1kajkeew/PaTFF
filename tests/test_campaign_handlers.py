from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.handlers.admin import (
    campaign_activate_handler,
    campaign_archive_handler,
    campaign_create_handler,
    campaign_list_handler,
    campaign_pause_handler,
)
from app.models import AuditLog, Campaign, InviteLink


@pytest.fixture
async def campaign_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'campaign_handlers.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


def make_message(actor_id: int = 101):
    return SimpleNamespace(
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=actor_id),
    )


def make_command(args: str | None):
    return SimpleNamespace(args=args)


def make_bot(*members):
    if not members:
        members = (
            SimpleNamespace(status="administrator"),
            SimpleNamespace(status="administrator", can_invite_users=True),
        )
    return SimpleNamespace(
        id=500,
        get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup")),
        get_chat_member=AsyncMock(side_effect=list(members)),
        send_message=AsyncMock(),
        create_chat_invite_link=AsyncMock(),
        revoke_chat_invite_link=AsyncMock(return_value=SimpleNamespace(is_revoked=True)),
    )


@pytest.mark.asyncio
async def test_admin_create_campaign_creates_draft_and_audit_event(campaign_engine) -> None:
    message = make_message()
    await campaign_create_handler(
        message,
        make_command("Spring opt-in | -1001234567890"),
        campaign_engine,
    )

    response = message.answer.await_args.args[0]
    assert "Campaign draft created." in response
    assert "Status: draft" in response
    assert "No messages or invite links" in response

    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        campaign = await session.scalar(
            select(Campaign).where(Campaign.name == "Spring opt-in")
        )
        audit = await session.scalar(
            select(AuditLog).where(AuditLog.action == "campaign.created")
        )

    assert campaign is not None
    assert campaign.target_chat_id == -1001234567890
    assert campaign.status == "draft"
    assert audit is not None
    assert audit.actor_telegram_id == 101
    assert audit.object_type == "campaign"
    assert audit.object_id == str(campaign.id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        None,
        "Missing delimiter",
        "Campaign | 123456",
        "Campaign | 0",
        "Campaign | not-a-chat-id",
    ],
)
async def test_admin_create_campaign_rejects_invalid_target_without_writes(
    campaign_engine,
    arguments: str | None,
) -> None:
    message = make_message()
    await campaign_create_handler(
        message,
        make_command(arguments),
        campaign_engine,
    )

    assert "Cannot create campaign" in message.answer.await_args.args[0]
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        campaign_count = await session.scalar(select(Campaign.id))
        audit_count = await session.scalar(select(AuditLog.id))
    assert campaign_count is None
    assert audit_count is None


@pytest.mark.asyncio
async def test_admin_list_campaigns_filters_and_escapes_dynamic_text(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            session.add(
                Campaign(
                    name="<b>unsafe title</b>",
                    target_chat_id=-1001234567890,
                    status="draft",
                )
            )

    message = make_message()
    await campaign_list_handler(
        message,
        make_command("draft 1"),
        campaign_engine,
    )

    response = message.answer.await_args.args[0]
    assert "Campaigns — page 1" in response
    assert "&lt;b&gt;unsafe title&lt;/b&gt;" in response
    assert "<b>unsafe title</b>" not in response
    assert "Status: draft" in response


@pytest.mark.asyncio
async def test_admin_activate_campaign_checks_actor_and_bot_and_only_updates_state(
    campaign_engine,
) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Activation",
                target_chat_id=-1001234567890,
                status="draft",
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id

    actor = SimpleNamespace(status="administrator")
    bot_member = SimpleNamespace(status="administrator", can_invite_users=True)
    bot = make_bot(actor, bot_member)
    message = make_message(actor_id=101)

    await campaign_activate_handler(
        message,
        make_command(str(campaign_id)),
        bot,
        campaign_engine,
    )

    response = message.answer.await_args.args[0]
    assert "is active after a fresh Telegram permission check" in response
    assert "does not send messages or create invite links" in response
    assert bot.get_chat_member.await_count == 2
    bot.send_message.assert_not_awaited()
    bot.create_chat_invite_link.assert_not_awaited()

    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.object_type == "campaign",
                AuditLog.object_id == str(campaign_id),
            )
        )
    assert campaign is not None
    assert campaign.status == "active"
    assert campaign.destination_verified_by_telegram_id == 101
    assert campaign.destination_verified_at is not None
    assert audit is not None
    assert audit.action == "campaign.status.draft.active"
    assert audit.actor_telegram_id == 101


@pytest.mark.asyncio
async def test_admin_activate_denies_when_operator_is_not_a_chat_admin(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Activation",
                target_chat_id=-1001234567890,
                status="draft",
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id

    bot = make_bot(
        SimpleNamespace(status="member"),
        SimpleNamespace(status="administrator", can_invite_users=True),
    )
    message = make_message()

    await campaign_activate_handler(
        message,
        make_command(str(campaign_id)),
        bot,
        campaign_engine,
    )

    assert "Campaign not activated" in message.answer.await_args.args[0]
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        audit = await session.scalar(select(AuditLog.id))
    assert campaign is not None
    assert campaign.status == "draft"
    assert campaign.destination_verified_at is None
    assert audit is None


@pytest.mark.asyncio
async def test_admin_activate_denies_when_bot_lacks_invite_permission(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Activation",
                target_chat_id=-1001234567890,
                status="draft",
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id

    bot = make_bot(
        SimpleNamespace(status="creator"),
        SimpleNamespace(status="administrator", can_invite_users=False),
    )
    message = make_message()

    await campaign_activate_handler(
        message,
        make_command(str(campaign_id)),
        bot,
        campaign_engine,
    )

    assert "permission to invite users" in message.answer.await_args.args[0]
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        audit = await session.scalar(select(AuditLog.id))
    assert campaign is not None
    assert campaign.status == "draft"
    assert audit is None


@pytest.mark.asyncio
async def test_admin_pause_and_archive_campaign_write_state_and_audit(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Stop safely",
                target_chat_id=-1001234567890,
                status="active",
                destination_verified_by_telegram_id=101,
                destination_verified_at=__import__("datetime").datetime.now(
                    __import__("datetime").UTC
                ),
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id
            session.add(
                InviteLink(
                    campaign_id=campaign_id,
                    invite_url="https://t.me/+campaign-stop",
                    name="Campaign stop",
                    creates_join_request=True,
                    created_by_telegram_id=101,
                )
            )

    message = make_message()
    bot = make_bot()
    await campaign_pause_handler(message, make_command(str(campaign_id)), bot, campaign_engine)
    bot.revoke_chat_invite_link.assert_awaited_once()
    assert "is paused" in message.answer.await_args.args[0]

    await campaign_archive_handler(message, make_command(str(campaign_id)), bot, campaign_engine)
    assert "is archived" in message.answer.await_args.args[0]

    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        audit_events = list(
            (
                await session.scalars(
                    select(AuditLog)
                    .where(AuditLog.object_id == str(campaign_id))
                    .order_by(AuditLog.id)
                )
            ).all()
        )
    assert campaign is not None
    assert campaign.status == "archived"
    async with factory() as session:
        link = await session.scalar(
            select(InviteLink).where(InviteLink.campaign_id == campaign_id)
        )
    assert link is not None
    assert link.revoked_at is not None
    assert [event.action for event in audit_events] == [
        "campaign.status.active.pausing",
        "campaign.invite_link.revoked",
        "campaign.status.pausing.paused",
        "campaign.status.paused.archiving",
        "campaign.status.archiving.archived",
    ]


@pytest.mark.asyncio
async def test_campaign_pause_stays_retryable_when_telegram_does_not_confirm_revocation(
    campaign_engine,
) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = Campaign(
                name="Retry cleanup",
                target_chat_id=-1001234567890,
                status="active",
                destination_verified_by_telegram_id=101,
                destination_verified_at=__import__("datetime").datetime.now(
                    __import__("datetime").UTC
                ),
            )
            session.add(campaign)
            await session.flush()
            campaign_id = campaign.id
            session.add(
                InviteLink(
                    campaign_id=campaign_id,
                    invite_url="https://t.me/+retry-cleanup",
                    name="Retry cleanup",
                    created_by_telegram_id=101,
                )
            )

    message = make_message()
    failed_bot = make_bot()
    failed_bot.revoke_chat_invite_link = AsyncMock(
        return_value=SimpleNamespace(is_revoked=False)
    )
    await campaign_pause_handler(
        message,
        make_command(str(campaign_id)),
        failed_bot,
        campaign_engine,
    )
    assert "remains in its stopping state" in message.answer.await_args.args[0]

    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        link = await session.scalar(
            select(InviteLink).where(InviteLink.campaign_id == campaign_id)
        )
    assert campaign is not None
    assert campaign.status == "pausing"
    assert link is not None
    assert link.revoked_at is None

    retry_bot = make_bot()
    await campaign_pause_handler(
        message,
        make_command(str(campaign_id)),
        retry_bot,
        campaign_engine,
    )
    assert "is paused" in message.answer.await_args.args[0]

    async with factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        link = await session.scalar(
            select(InviteLink).where(InviteLink.campaign_id == campaign_id)
        )
    assert campaign is not None
    assert campaign.status == "paused"
    assert link is not None
    assert link.revoked_at is not None
