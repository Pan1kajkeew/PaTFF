"""Private-chat interface for explicitly declared user interests."""

import logging
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.services.interests import (
    InterestDomainError,
    add_interest,
    list_user_interests,
    remove_interest,
)

router = Router(name="interests")
logger = logging.getLogger(__name__)


def _private_user(message: Message) -> bool:
    return message.chat.type == "private" and message.from_user is not None


@router.message(Command("interests"))
async def interests_list_handler(message: Message, db_engine: AsyncEngine) -> None:
    if not _private_user(message):
        await message.answer("For privacy, manage interests in a private chat with this bot.")
        return
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            items = await list_user_interests(session, telegram_user_id=message.from_user.id)
    except InterestDomainError as exc:
        await message.answer(str(exc))
        return
    except SQLAlchemyError:
        logger.exception("Could not read declared interests")
        await message.answer("Interests are temporarily unavailable.")
        return
    if not items:
        await message.answer("You have not added any interests yet. Use /interest_add TOPIC.")
        return
    lines = [f"• {escape(item.interest)}" for item in items]
    await message.answer("Your declared interests:\n" + "\n".join(lines))


@router.message(Command("interest_add"))
async def interest_add_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    if not _private_user(message):
        await message.answer("For privacy, manage interests in a private chat with this bot.")
        return
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            async with session.begin():
                item = await add_interest(
                    session,
                    telegram_user_id=message.from_user.id,
                    interest=command.args or "",
                )
    except InterestDomainError as exc:
        await message.answer(str(exc))
        return
    except SQLAlchemyError:
        logger.exception("Could not save a declared interest")
        await message.answer("Interest could not be saved. Please try again.")
        return
    await message.answer(f"Added your interest: {escape(item.interest)}")


@router.message(Command("interest_remove"))
async def interest_remove_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    if not _private_user(message):
        await message.answer("For privacy, manage interests in a private chat with this bot.")
        return
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            async with session.begin():
                removed = await remove_interest(
                    session,
                    telegram_user_id=message.from_user.id,
                    interest=command.args or "",
                )
    except InterestDomainError as exc:
        await message.answer(str(exc))
        return
    except SQLAlchemyError:
        logger.exception("Could not remove a declared interest")
        await message.answer("Interest could not be removed. Please try again.")
        return
    await message.answer("Interest removed." if removed else "That interest was not found.")
