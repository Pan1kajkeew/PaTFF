from datetime import UTC, datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Chat, Message, Update, User

from app.handlers.admin import router as admin_router


@pytest.mark.asyncio
async def test_admin_command_dispatch_enforces_numeric_user_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Settings:
        admin_id_set = frozenset({123})

    responses: list[tuple[int, str]] = []

    async def capture_answer(message: Message, text: str, **_kwargs) -> None:
        responses.append((message.chat.id, text))

    monkeypatch.setattr("app.filters.admin.get_settings", lambda: Settings())
    monkeypatch.setattr(Message, "answer", capture_answer)

    bot = Bot(token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi")
    dispatcher = Dispatcher()
    dispatcher.include_router(admin_router)

    def build_update(
        update_id: int,
        chat_id: int,
        sender: User | None,
        text: str = "/admin",
    ) -> Update:
        return Update(
            update_id=update_id,
            message=Message(
                message_id=update_id,
                date=datetime.now(UTC),
                chat=Chat(id=chat_id, type="private"),
                from_user=sender,
                text=text,
            ),
        )

    updates = [
        build_update(
            1,
            123,
            User(id=123, is_bot=False, first_name="Admin"),
        ),
        build_update(
            2,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
        ),
        build_update(3, 789, None),
        build_update(
            4,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/community_add channel | @deniedchannel | Unauthorized attempt",
        ),
        build_update(
            5,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/community_list",
        ),
        build_update(
            6,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/community_verify 1 verified https://directory.example/proof",
        ),
    ]

    try:
        for update in updates:
            await dispatcher.feed_update(bot, update)
    finally:
        await bot.session.close()

    assert responses == [
        (
            123,
            "Admin access confirmed.\n"
            "V1 infrastructure is active; discovery and campaign controls are not enabled yet.\n"
            "Available catalog commands:\n"
            "/community_add — add public community metadata\n"
            "/community_list — browse catalog records\n"
            "/community_verify — review a catalog record\n"
            "No member lists or unsolicited messaging are collected or sent.",
        ),
        (
            456,
            "Access denied. This command is available to configured administrators only.",
        ),
        (
            789,
            "Access denied. This command is available to configured administrators only.",
        ),
        (
            456,
            "Access denied. Community catalog commands are available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Community catalog commands are available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Community catalog commands are available to "
            "configured administrators only.",
        ),
    ]
