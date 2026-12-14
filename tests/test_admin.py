"""Authorization tests for administrator-only Telegram commands."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.filters.admin import AdminFilter
from app.handlers.admin import admin_denied, admin_panel


@pytest.mark.asyncio
async def test_admin_filter_accepts_configured_numeric_user_id(monkeypatch) -> None:
    settings = Settings(bot_token="test-token", admin_ids="101, 202")
    monkeypatch.setattr("app.filters.admin.get_settings", lambda: settings)

    allowed = await AdminFilter()(SimpleNamespace(from_user=SimpleNamespace(id=202)))

    assert allowed is True


@pytest.mark.asyncio
async def test_admin_filter_rejects_unconfigured_user_id(monkeypatch) -> None:
    settings = Settings(bot_token="test-token", admin_ids="101")
    monkeypatch.setattr("app.filters.admin.get_settings", lambda: settings)

    allowed = await AdminFilter()(SimpleNamespace(from_user=SimpleNamespace(id=202)))

    assert allowed is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "event",
    [
        SimpleNamespace(from_user=None),
        SimpleNamespace(),
    ],
)
async def test_admin_filter_rejects_event_without_sender(event, monkeypatch) -> None:
    settings = Settings(bot_token="test-token", admin_ids="101")
    monkeypatch.setattr("app.filters.admin.get_settings", lambda: settings)

    assert await AdminFilter()(event) is False


@pytest.mark.asyncio
async def test_admin_filter_fails_closed_when_admin_list_is_empty(monkeypatch) -> None:
    settings = Settings(bot_token="test-token", admin_ids="")
    monkeypatch.setattr("app.filters.admin.get_settings", lambda: settings)

    allowed = await AdminFilter()(SimpleNamespace(from_user=SimpleNamespace(id=101)))

    assert allowed is False


@pytest.mark.asyncio
async def test_admin_panel_discloses_only_enabled_infrastructure_scope() -> None:
    message = SimpleNamespace(answer=AsyncMock())

    await admin_panel(message)

    message.answer.assert_awaited_once_with(
        "Admin access confirmed.\n"
        "V2 infrastructure is active; campaign management is metadata-only "
        "and does not send messages.\n"
        "Available catalog commands:\n"
        "/community_add — add public community metadata\n"
        "/community_list — browse catalog records\n"
        "/community_verify — review a catalog record\n"
        "Campaign commands:\n"
        "/campaign_create — create a draft for an operator-administered group/channel\n"
        "/campaigns — list campaign records\n"
        "/campaign_activate — verify permissions and mark a campaign active\n"
        "/campaign_pause and /campaign_archive — revoke active links and stop campaign operations\n"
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
        "No member lists or unsolicited messaging are collected or sent."
    )


@pytest.mark.asyncio
async def test_admin_denied_returns_access_denied_message() -> None:
    message = SimpleNamespace(answer=AsyncMock())

    await admin_denied(message)

    message.answer.assert_awaited_once_with(
        "Access denied. This command is available to configured administrators only."
    )
