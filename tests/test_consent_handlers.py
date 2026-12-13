"""Telegram consent UX tests; actions must be explicit and purpose-specific."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.handlers.consent import (
    ConsentAction,
    consent_grant_handler,
    consent_menu_handler,
    consent_notice_handler,
    consent_revoke_handler,
)
from app.models import ConsentEvent
from app.services.consent import CONSENT_NOTICE_VERSIONS, grant_consent, has_active_consent


@pytest.fixture
async def consent_engine(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'consent_ui.db'}")
    await initialize_database(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


def make_message(user_id: int = 9101, chat_type: str = "private"):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(type=chat_type),
        answer=AsyncMock(),
    )


def make_callback(user_id: int = 9101, chat_type: str = "private"):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        message=SimpleNamespace(
            chat=SimpleNamespace(type=chat_type),
            answer=AsyncMock(),
        ),
        answer=AsyncMock(),
    )


@pytest.mark.asyncio
async def test_consent_menu_shows_status_and_does_not_create_consent(consent_engine) -> None:
    message = make_message()
    await consent_menu_handler(message, consent_engine)

    response = message.answer.await_args.args[0]
    keyboard = message.answer.await_args.kwargs["reply_markup"]
    assert "No consent is granted by /start." in response
    assert "Campaign updates: not granted" in response
    assert "Interest-based segmentation: not granted" in response
    assert len(keyboard.inline_keyboard) == 2

    factory = async_sessionmaker(consent_engine)
    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())
    assert events == []


@pytest.mark.asyncio
async def test_group_chat_cannot_view_consent_menu_or_status(consent_engine) -> None:
    message = make_message(chat_type="group")

    await consent_menu_handler(message, consent_engine)

    assert "private chat" in message.answer.await_args.args[0]
    assert "reply_markup" not in message.answer.await_args.kwargs
    factory = async_sessionmaker(consent_engine)
    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())
    assert events == []


@pytest.mark.asyncio
async def test_group_chat_cannot_view_notice_grant_or_revoke_consent(consent_engine) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            await grant_consent(
                session,
                telegram_user_id=9151,
                purpose="campaign_updates",
                notice_version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            )

    callbacks = [
        (
            ConsentAction(
                action="notice",
                purpose="campaign_updates",
                version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            ),
            consent_notice_handler,
            (),
        ),
        (
            ConsentAction(
                action="grant",
                purpose="campaign_updates",
                version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            ),
            consent_grant_handler,
            (consent_engine,),
        ),
        (
            ConsentAction(
                action="revoke",
                purpose="campaign_updates",
                version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
            ),
            consent_revoke_handler,
            (consent_engine,),
        ),
    ]

    for data, handler, extra_args in callbacks:
        callback = make_callback(user_id=9151, chat_type="group")
        await handler(callback, data, *extra_args)
        callback.answer.assert_awaited_once()
        assert callback.answer.await_args.kwargs["show_alert"] is True
        callback.message.answer.assert_not_awaited()

    async with factory() as session:
        current = await has_active_consent(
            session,
            telegram_user_id=9151,
            purpose="campaign_updates",
        )
        events = list((await session.scalars(select(ConsentEvent))).all())
    assert current is True
    assert len(events) == 1


@pytest.mark.asyncio
async def test_consent_menu_requires_direct_user_account(consent_engine) -> None:
    message = SimpleNamespace(
        from_user=None,
        chat=SimpleNamespace(type="private"),
        answer=AsyncMock(),
    )

    await consent_menu_handler(message, consent_engine)

    assert "Telegram user account is required" in message.answer.await_args.args[0]
    factory = async_sessionmaker(consent_engine)
    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())
    assert events == []


@pytest.mark.asyncio
async def test_consent_notice_requires_a_second_explicit_grant_action() -> None:
    callback = make_callback()
    data = ConsentAction(
        action="notice",
        purpose="campaign_updates",
        version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
    )

    await consent_notice_handler(callback, data)

    callback.answer.assert_awaited_once_with()
    notice = callback.message.answer.await_args.args[0]
    keyboard = callback.message.answer.await_args.kwargs["reply_markup"]
    assert "Campaign updates" in notice
    assert "Notice version: 1.0" in notice
    assert "No consent has been recorded yet." in notice
    assert keyboard.inline_keyboard[0][0].text == "I agree"
    assert ConsentAction.unpack(
        keyboard.inline_keyboard[0][0].callback_data
    ).action == "grant"


@pytest.mark.asyncio
async def test_consent_grant_adds_one_event_and_is_idempotent(consent_engine) -> None:
    data = ConsentAction(
        action="grant",
        purpose="campaign_updates",
        version=CONSENT_NOTICE_VERSIONS["campaign_updates"],
    )
    callback = make_callback(user_id=9202)

    await consent_grant_handler(callback, data, consent_engine)

    first_response = callback.message.answer.await_args.args[0]
    assert "consent is now active" in first_response
    callback.answer.assert_awaited_once_with("Consent is active.")

    duplicate_callback = make_callback(user_id=9202)
    await consent_grant_handler(duplicate_callback, data, consent_engine)
    assert "already active" in duplicate_callback.message.answer.await_args.args[0]

    factory = async_sessionmaker(consent_engine)
    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())
        active = await has_active_consent(
            session,
            telegram_user_id=9202,
            purpose="campaign_updates",
        )
    assert len(events) == 1
    assert active is True


@pytest.mark.asyncio
async def test_consent_revoke_appends_event_and_disables_active_consent(consent_engine) -> None:
    factory = async_sessionmaker(consent_engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            await grant_consent(
                session,
                telegram_user_id=9303,
                purpose="interest_segmentation",
                notice_version=CONSENT_NOTICE_VERSIONS["interest_segmentation"],
            )

    callback = make_callback(user_id=9303)
    await consent_revoke_handler(
        callback,
        ConsentAction(
            action="revoke",
            purpose="interest_segmentation",
            version=CONSENT_NOTICE_VERSIONS["interest_segmentation"],
        ),
        consent_engine,
    )

    assert "consent withdrawn" in callback.message.answer.await_args.args[0].lower()
    async with factory() as session:
        events = list(
            (
                await session.scalars(
                    select(ConsentEvent)
                    .where(ConsentEvent.telegram_user_id == 9303)
                    .order_by(ConsentEvent.id.asc())
                )
            ).all()
        )
        active = await has_active_consent(
            session,
            telegram_user_id=9303,
            purpose="interest_segmentation",
        )
    assert [event.event_type for event in events] == ["granted", "revoked"]
    assert active is False


@pytest.mark.asyncio
async def test_stale_notice_version_is_rejected_without_recording_consent() -> None:
    callback = make_callback()
    await consent_notice_handler(
        callback,
        ConsentAction(
            action="notice",
            purpose="campaign_updates",
            version="0.9",
        ),
    )
    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True
    callback.message.answer.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_callback_purpose_cannot_create_consent(consent_engine) -> None:
    callback = make_callback(user_id=9404)
    await consent_grant_handler(
        callback,
        ConsentAction(action="grant", purpose="unknown", version="1.0"),
        consent_engine,
    )

    callback.answer.assert_awaited_once()
    assert callback.answer.await_args.kwargs["show_alert"] is True
    callback.message.answer.assert_not_awaited()

    factory = async_sessionmaker(consent_engine)
    async with factory() as session:
        events = list((await session.scalars(select(ConsentEvent))).all())
    assert events == []
