import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import _migration_config, build_engine, initialize_database
from app.models import Campaign
from app.services.campaigns import (
    CampaignDestinationProof,
    CampaignDomainError,
    create_campaign,
    list_campaigns,
    transition_campaign,
    verify_campaign_destination,
)


@pytest.fixture
async def campaign_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'campaigns.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_create_campaign_only_accepts_negative_group_or_channel_ids(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = await create_campaign(
                session,
                name="  Spring community campaign  ",
                target_chat_id=-1001234567890,
            )

    assert campaign.name == "Spring community campaign"
    assert campaign.target_chat_id == -1001234567890
    assert campaign.status == "draft"
    assert campaign.destination_verified_at is None
    assert campaign.destination_verified_by_telegram_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("target_chat_id", [0, 123456, -0])
async def test_create_campaign_rejects_non_group_chat_identifiers(
    campaign_engine,
    target_chat_id: int,
) -> None:
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        with pytest.raises(CampaignDomainError):
            await create_campaign(
                session,
                name="Invalid target",
                target_chat_id=target_chat_id,
            )


@pytest.mark.asyncio
async def test_create_campaign_rejects_boolean_and_invalid_name(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        with pytest.raises(CampaignDomainError):
            await create_campaign(session, name="Valid", target_chat_id=True)
        with pytest.raises(CampaignDomainError):
            await create_campaign(session, name=" " * 3, target_chat_id=-1001234567890)
        with pytest.raises(CampaignDomainError):
            await create_campaign(
                session,
                name="x" * 161,
                target_chat_id=-1001234567890,
            )


@pytest.mark.asyncio
async def test_destination_verification_requires_operator_and_bot_admin_rights() -> None:
    actor = SimpleNamespace(status="administrator")
    bot_member = SimpleNamespace(status="administrator", can_invite_users=True)
    bot = SimpleNamespace(
        id=500,
        get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup")),
        get_chat_member=AsyncMock(side_effect=[actor, bot_member]),
    )

    proof = await verify_campaign_destination(
        bot,
        target_chat_id=-1001234567890,
        actor_telegram_id=123,
    )

    assert proof.actor_telegram_id == 123
    assert proof.verified_at.tzinfo is not None
    assert bot.get_chat_member.await_count == 2
    assert bot.get_chat_member.await_args_list[0].kwargs == {
        "chat_id": -1001234567890,
        "user_id": 123,
    }
    assert bot.get_chat_member.await_args_list[1].kwargs == {
        "chat_id": -1001234567890,
        "user_id": 500,
    }


@pytest.mark.asyncio
async def test_destination_verification_rejects_actor_without_admin_status() -> None:
    bot = SimpleNamespace(
        id=500,
        get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup")),
        get_chat_member=AsyncMock(
            side_effect=[
                SimpleNamespace(status="member"),
                SimpleNamespace(status="administrator", can_invite_users=True),
            ]
        ),
    )
    with pytest.raises(CampaignDomainError, match="operator account"):
        await verify_campaign_destination(
            bot,
            target_chat_id=-1001234567890,
            actor_telegram_id=123,
        )


@pytest.mark.asyncio
async def test_destination_verification_rejects_bot_without_invite_permission() -> None:
    bot = SimpleNamespace(
        id=500,
        get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup")),
        get_chat_member=AsyncMock(
            side_effect=[
                SimpleNamespace(status="creator"),
                SimpleNamespace(status="administrator", can_invite_users=False),
            ]
        ),
    )
    with pytest.raises(CampaignDomainError, match="permission to invite users"):
        await verify_campaign_destination(
            bot,
            target_chat_id=-1001234567890,
            actor_telegram_id=123,
        )


@pytest.mark.asyncio
async def test_campaign_activation_rejects_proof_for_a_different_target_chat(
    campaign_engine,
) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = await create_campaign(
                session,
                name="Target proof binding",
                target_chat_id=-1001234567890,
            )
            proof = CampaignDestinationProof(
                target_chat_id=-1009876543210,
                bot_telegram_id=500,
                actor_telegram_id=123,
                verified_at=datetime.now(UTC),
            )
            with pytest.raises(CampaignDomainError, match="different target chat"):
                await transition_campaign(
                    session,
                    campaign,
                    new_status="active",
                    destination_proof=proof,
                )
            assert campaign.status == "draft"
            assert campaign.destination_verified_at is None


@pytest.mark.asyncio
async def test_campaign_activation_requires_a_fresh_destination_proof(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = await create_campaign(
                session,
                name="Activation gate",
                target_chat_id=-1001234567890,
            )
            with pytest.raises(CampaignDomainError, match="requires fresh proof"):
                await transition_campaign(session, campaign, new_status="active")

            stale_proof = CampaignDestinationProof(
                target_chat_id=-1001234567890,
                bot_telegram_id=500,
                actor_telegram_id=123,
                verified_at=datetime.now(UTC) - timedelta(minutes=6),
            )
            with pytest.raises(CampaignDomainError, match="expired"):
                await transition_campaign(
                    session,
                    campaign,
                    new_status="active",
                    destination_proof=stale_proof,
                )

            future_proof = CampaignDestinationProof(
                target_chat_id=-1001234567890,
                bot_telegram_id=500,
                actor_telegram_id=123,
                verified_at=datetime.now(UTC) + timedelta(minutes=1),
            )
            with pytest.raises(CampaignDomainError, match="expired"):
                await transition_campaign(
                    session,
                    campaign,
                    new_status="active",
                    destination_proof=future_proof,
                )


@pytest.mark.asyncio
async def test_campaign_lifecycle_requires_fresh_check_on_resume_and_archive_is_terminal(
    campaign_engine,
) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            campaign = await create_campaign(
                session,
                name="Lifecycle",
                target_chat_id=-1001234567890,
            )
            proof = CampaignDestinationProof(
                target_chat_id=-1001234567890,
                bot_telegram_id=500,
                actor_telegram_id=123,
                verified_at=datetime.now(UTC),
            )
            await transition_campaign(
                session,
                campaign,
                new_status="active",
                destination_proof=proof,
            )
            assert campaign.status == "active"
            assert campaign.destination_verified_by_telegram_id == 123
            assert campaign.destination_verified_at is not None

            await transition_campaign(session, campaign, new_status="pausing")
            assert campaign.status == "pausing"

            await transition_campaign(session, campaign, new_status="pausing")
            assert campaign.status == "pausing"
            await transition_campaign(session, campaign, new_status="paused")
            assert campaign.status == "paused"

            with pytest.raises(CampaignDomainError, match="requires fresh proof"):
                await transition_campaign(session, campaign, new_status="active")

            await transition_campaign(
                session,
                campaign,
                new_status="active",
                destination_proof=CampaignDestinationProof(
                    target_chat_id=-1001234567890,
                    bot_telegram_id=500,
                    actor_telegram_id=123,
                    verified_at=datetime.now(UTC),
                ),
            )
            await transition_campaign(session, campaign, new_status="archiving")
            assert campaign.status == "archiving"
            await transition_campaign(session, campaign, new_status="archiving")
            assert campaign.status == "archiving"
            await transition_campaign(session, campaign, new_status="archived")
            assert campaign.status == "archived"
            with pytest.raises(CampaignDomainError, match="not allowed"):
                await transition_campaign(
                    session,
                    campaign,
                    new_status="active",
                    destination_proof=CampaignDestinationProof(
                        target_chat_id=-1001234567890,
                        bot_telegram_id=500,
                        actor_telegram_id=123,
                        verified_at=datetime.now(UTC),
                    ),
                )


@pytest.mark.asyncio
async def test_campaign_list_filter_and_pagination(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            first = await create_campaign(
                session, name="First", target_chat_id=-1001001
            )
            second = await create_campaign(
                session, name="Second", target_chat_id=-1001002
            )
            third = await create_campaign(
                session, name="Third", target_chat_id=-1001003
            )
            await transition_campaign(
                session,
                second,
                new_status="active",
                destination_proof=CampaignDestinationProof(
                    target_chat_id=-1001002,
                    bot_telegram_id=500,
                    actor_telegram_id=123,
                    verified_at=datetime.now(UTC),
                ),
            )

        page_one = await list_campaigns(session, limit=2, offset=0)
        page_two = await list_campaigns(session, limit=2, offset=2)
        active = await list_campaigns(session, status="active")

    assert [item.id for item in page_one] == [third.id, second.id]
    assert [item.id for item in page_two] == [first.id]
    assert [item.id for item in active] == [second.id]


@pytest.mark.asyncio
async def test_database_rejects_campaign_target_without_group_id(campaign_engine) -> None:
    factory = async_sessionmaker(campaign_engine)
    async with factory() as session:
        session.add(Campaign(name="Invalid", target_chat_id=123, status="draft"))
        with pytest.raises(DBAPIError):
            await session.commit()
        await session.rollback()


@pytest.mark.asyncio
async def test_campaign_lifecycle_downgrade_refuses_existing_campaigns(
    campaign_engine,
    tmp_path,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'campaigns.db'}"
    factory = async_sessionmaker(campaign_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            await create_campaign(
                session,
                name="Preserve me",
                target_chat_id=-1001234567890,
            )

    config = _migration_config(database_url)
    with pytest.raises(RuntimeError, match="Cannot downgrade campaign lifecycle"):
        await asyncio.to_thread(
            command.downgrade,
            config,
            "0003_consent_event_ledger",
        )

    async with campaign_engine.connect() as connection:
        count = await connection.scalar(text("SELECT COUNT(*) FROM campaigns"))
        revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert count == 1
    assert revision == "0004_campaign_lifecycle"
