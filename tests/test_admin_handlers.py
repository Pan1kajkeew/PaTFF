from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.handlers.admin import admin_denied, admin_panel


@pytest.mark.asyncio
async def test_admin_panel_returns_confirmation_to_authorized_handler() -> None:
    message = SimpleNamespace(answer=AsyncMock())

    await admin_panel(message)

    message.answer.assert_awaited_once()
    response = message.answer.await_args.args[0]
    assert "Admin access confirmed." in response
    assert "campaign management is metadata-only" in response
    assert "/campaign_create" in response
    assert "does not send messages" in response


@pytest.mark.asyncio
async def test_admin_denied_returns_no_privileged_information() -> None:
    message = SimpleNamespace(answer=AsyncMock())

    await admin_denied(message)

    message.answer.assert_awaited_once_with(
        "Access denied. This command is available to configured administrators only."
    )
