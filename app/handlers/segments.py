"""Administrator-only, privacy-thresholded aggregate topic reporting."""

import logging
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.filters.admin import AdminFilter
from app.services.interests import get_aggregate_interest_counts

router = Router(name="segments")
logger = logging.getLogger(__name__)


@router.message(Command("segment_counts"), AdminFilter())
async def segment_counts_handler(message: Message, db_engine: AsyncEngine) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            counts = await get_aggregate_interest_counts(session)
    except SQLAlchemyError:
        logger.exception("Could not build aggregate interest report")
        await message.answer("Aggregate report is temporarily unavailable.")
        return
    if not counts:
        await message.answer(
            "No topic segment currently meets the minimum cohort size of "
            "five consenting users."
        )
        return
    lines = [
        "<b>Declared interest segments</b>",
        "Only topics shared by at least five currently consenting users are shown.",
    ]
    lines.extend(f"• {escape(topic)}: {count}" for topic, count in counts)
    await message.answer("\n".join(lines))


@router.message(Command("segment_counts"))
async def segment_counts_denied(message: Message) -> None:
    await message.answer("Access denied. Aggregate segment reports are administrator-only.")
