from datetime import UTC, datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Chat, Message, Update, User

from app.handlers.admin import router as admin_router
from app.handlers.discovery import router as discovery_router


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
    dispatcher.include_router(discovery_router)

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
        build_update(
            7,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/campaign_create Spring | -1001234567890",
        ),
        build_update(
            8,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/campaigns",
        ),
        build_update(
            9,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/campaign_activate 1",
        ),
        build_update(
            10,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/campaign_pause 1",
        ),
        build_update(
            11,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/campaign_archive 1",
        ),
        build_update(
            12,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/invite_create 1 | Unauthorized | 24",
        ),
        build_update(
            13,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/invite_list 1",
        ),
        build_update(
            14,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/invite_revoke 1",
        ),
        build_update(
            15,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/source_add Directory | https://directory.example/feed.xml",
        ),
        build_update(
            16,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/sources",
        ),
        build_update(
            17,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/source_scan 1",
        ),
        build_update(
            18,
            456,
            User(id=456, is_bot=False, first_name="Non-admin"),
            "/source_disable 1",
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
            "V1 infrastructure is active; campaign management is metadata-only "
            "and does not send messages.\n"
            "Available catalog commands:\n"
            "/community_add — add public community metadata\n"
            "/community_list — browse catalog records\n"
            "/community_verify — review a catalog record\n"
            "Campaign commands:\n"
            "/campaign_create — create a draft for an operator-administered group/channel\n"
            "/campaigns — list campaign records\n"
            "/campaign_activate — verify permissions and mark a campaign active\n"
            "/campaign_pause and /campaign_archive — revoke active links and "
            "stop campaign operations\n"
            "Public feed discovery commands:\n"
            "/source_add — register an allowlisted RSS/Atom directory feed\n"
            "/sources — list registered feeds\n"
            "/source_scan — import public Telegram links as pending catalog records\n"
            "/source_enable and /source_disable — control a feed source\n"
            "Invite-link commands:\n"
            "/invite_create — create an expiring join-request link for an active campaign\n"
            "/invite_list — list links for a campaign\n"
            "/invite_revoke — revoke one link\n"
            "Links are created only for destinations you administer. "
            "The bot does not send them to users.\n"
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
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Campaign and invite-link management is available to "
            "configured administrators only.",
        ),
        (
            456,
            "Access denied. Public feed discovery is administrator-only.",
        ),
        (
            456,
            "Access denied. Public feed discovery is administrator-only.",
        ),
        (
            456,
            "Access denied. Public feed discovery is administrator-only.",
        ),
        (
            456,
            "Access denied. Public feed discovery is administrator-only.",
        ),
    ]
