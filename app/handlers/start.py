"""Start command handler."""
from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

router = Router(name="start")


@router.message(CommandStart())
async def start_handler(message: Message) -> None:
    await message.answer(
        "Telegram Audience Manager is running.\n"
        "Community discovery and campaign tools will be enabled in later milestones."
    )
