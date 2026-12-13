from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.handlers.general import health_handler, help_handler, unknown_command_handler


@pytest.mark.asyncio
async def test_help_handler_lists_supported_commands() -> None:
    message = SimpleNamespace(answer=AsyncMock())
    await help_handler(message)
    message.answer.assert_awaited_once()
    assert "/health" in message.answer.await_args.args[0]
    assert "/consent" in message.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_unknown_command_handler_points_to_help() -> None:
    message = SimpleNamespace(answer=AsyncMock())
    await unknown_command_handler(message)
    message.answer.assert_awaited_once_with(
        "Unknown command. Send /help to see available commands."
    )


@pytest.mark.asyncio
async def test_health_handler_checks_database_and_reports_healthy() -> None:
    connection = AsyncMock()
    engine = SimpleNamespace(connect=lambda: _async_context(connection))
    message = SimpleNamespace(answer=AsyncMock())

    await health_handler(message, engine)

    connection.execute.assert_awaited_once()
    message.answer.assert_awaited_once_with(
        "Service status: healthy. Database connection is available."
    )


class _async_context:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, traceback):
        return False
