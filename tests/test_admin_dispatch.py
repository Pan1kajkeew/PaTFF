from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Chat, Message, Update, User

from app.handlers.admin import router as admin_router


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sender_id", "expected_response"),
    [
        (
            123,
            "Admin access confirmed.\n"
            "V1 infrastructure is active; discovery and campaign controls are not enabled yet.",
        ),
        (
            456,
            "Access denied. This command is available to configured administrators only.",
        ),
    ],
)
async def test_admin_command_dispatch_enforces_numeric_user_allowlist(
    monkeypatch: pytest.MonkeyPatch,
    sender_id: int,
    expected_response: str,
) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())

    bot = Bot(token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi")
    send_message = AsyncMock()
    monkeypatch.setattr(bot, "send_message", send_message)

    dispatcher = Dispatcher()
    dispatcher.include_router(admin_router)
    update = Update(
        update_id=1,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=sender_id, type="private"),
            from_user=User(
                id=sender_id,
                is_bot=False,
                first_name="Test",
            ),
            text="/admin",
        ),
    )

    try:
        await dispatcher.feed_update(bot, update)
    finally:
        await bot.session.close()

    send_message.assert_awaited_once()
    assert send_message.await_args.kwargs["text"] == expected_response
