"""Consent-gated interest collection and privacy-thresholded segmentation tests."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.handlers.consent import ConsentAction, consent_revoke_handler
from app.models import ConsentEvent, InterestProfile
from app.services.consent import CONSENT_NOTICE_VERSIONS, grant_consent
from app.services.interests import (
    InterestDomainError,
    add_interest,
    get_aggregate_interest_counts,
    list_user_interests,
    remove_interest,
)


@pytest.fixture
async def engine(tmp_path):
    db = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'interests.db'}")
    await initialize_database(db)
    try:
        yield db
    finally:
        await db.dispose()


async def grant_interest_consent(factory, user_id: int) -> None:
    async with factory() as session:
        async with session.begin():
            await grant_consent(
                session,
                telegram_user_id=user_id,
                purpose="interest_segmentation",
                notice_version=CONSENT_NOTICE_VERSIONS["interest_segmentation"],
            )


@pytest.mark.asyncio
async def test_interest_operations_require_current_consent(engine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        with pytest.raises(InterestDomainError, match="consent"):
            await add_interest(session, telegram_user_id=101, interest="Python")
        with pytest.raises(InterestDomainError, match="consent"):
            await list_user_interests(session, telegram_user_id=101)
        with pytest.raises(InterestDomainError, match="consent"):
            await remove_interest(session, telegram_user_id=101, interest="Python")


@pytest.mark.asyncio
async def test_user_can_add_list_and_remove_only_declared_topics(engine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    await grant_interest_consent(factory, 201)
    async with factory() as session:
        async with session.begin():
            await add_interest(session, telegram_user_id=201, interest="  Python   development ")
            items = await list_user_interests(session, telegram_user_id=201)
            assert [item.interest for item in items] == ["Python development"]
            removed = await remove_interest(
                session, telegram_user_id=201, interest="PYTHON DEVELOPMENT"
            )
            assert removed is True
            assert await list_user_interests(session, telegram_user_id=201) == []


@pytest.mark.asyncio
async def test_duplicate_is_casefolded_and_whitespace_normalized(engine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    await grant_interest_consent(factory, 202)
    async with factory() as session:
        async with session.begin():
            await add_interest(session, telegram_user_id=202, interest="Machine Learning")
    async with factory() as session:
        with pytest.raises(InterestDomainError, match="already"):
            async with session.begin():
                await add_interest(session, telegram_user_id=202, interest=" machine   learning ")


@pytest.mark.asyncio
async def test_interest_validation_and_ten_item_limit(engine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    await grant_interest_consent(factory, 203)
    async with factory() as session:
        async with session.begin():
            with pytest.raises(InterestDomainError):
                await add_interest(session, telegram_user_id=203, interest=" ")
            with pytest.raises(InterestDomainError):
                await add_interest(session, telegram_user_id=203, interest="x" * 65)
            for index in range(10):
                await add_interest(session, telegram_user_id=203, interest=f"topic {index}")
    async with factory() as session:
        with pytest.raises(InterestDomainError, match="at most"):
            async with session.begin():
                await add_interest(session, telegram_user_id=203, interest="eleventh topic")


@pytest.mark.asyncio
async def test_aggregate_counts_only_consented_cohorts_of_at_least_five(engine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for user_id in range(300, 305):
        await grant_interest_consent(factory, user_id)
        topic = "Dota 2" if user_id < 303 else "dota 2"
        async with factory() as session:
            async with session.begin():
                await add_interest(session, telegram_user_id=user_id, interest=topic)
    for user_id in range(310, 315):
        await grant_interest_consent(factory, user_id)
        async with factory() as session:
            async with session.begin():
                await add_interest(session, telegram_user_id=user_id, interest="Python")
    async with factory() as session:
        rows = await get_aggregate_interest_counts(session)
    assert rows == [("Dota 2", 5), ("Python", 5)]

    # Revocation must immediately remove the user's interest rows and suppress a
    # segment that no longer meets the minimum cohort size.
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=304),
        message=SimpleNamespace(
            chat=SimpleNamespace(type="private"),
            answer=AsyncMock(),
        ),
        answer=AsyncMock(),
    )
    await consent_revoke_handler(
        callback,
        ConsentAction(
            action="revoke",
            purpose="interest_segmentation",
            version=CONSENT_NOTICE_VERSIONS["interest_segmentation"],
        ),
        engine,
    )
    async with factory() as session:
        rows = await get_aggregate_interest_counts(session)
        remaining = list((await session.scalars(
            select(InterestProfile).where(InterestProfile.telegram_user_id == 304)
        )).all())
        events = list((await session.scalars(
            select(ConsentEvent).where(ConsentEvent.telegram_user_id == 304)
        )).all())
    assert rows == [("Python", 5)]
    assert remaining == []
    assert [event.event_type for event in events] == ["granted", "revoked"]


@pytest.mark.asyncio
async def test_minimum_segment_threshold_cannot_be_lowered(engine) -> None:
    factory = async_sessionmaker(engine)
    async with factory() as session:
        with pytest.raises(InterestDomainError, match="cannot be lower than five"):
            await get_aggregate_interest_counts(session, min_segment_size=1)
