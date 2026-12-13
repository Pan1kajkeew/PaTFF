"""General user-facing commands and fallback handling."""
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

router = Router(name="general")
logger = logging.getLogger(__name__)


@router.message(Command("help"))
async def help_handler(message: Message) -> None:
    await message.answer(
        "Telegram Audience Manager\n"
        "Available commands:\n"
        "/start — start the bot\n"
        "/help — show this help\n"
        "/health — check service availability\n"
        "/consent — review or withdraw optional consent\n"
        "/admin — administrator panel"
    )


@router.message(Command("health"))
async def health_handler(message: Message, db_engine: AsyncEngine) -> None:
    try:
        async with db_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        await message.answer("Service status: degraded. Database check failed.")
        return

    await message.answer("Service status: healthy. Database connection is available.")


@router.message(F.text.startswith("/"))
async def unknown_command_handler(message: Message) -> None:
    await message.answer("Unknown command. Send /help to see available commands.")
