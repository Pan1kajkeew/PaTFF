"""Start command handler."""
from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

router = Router(name="start")


@router.message(CommandStart())
async def start_handler(message: Message) -> None:
    await message.answer(
        "Telegram Audience Manager is running.\n"
        "Use /consent to review optional, purpose-specific consent notices.\n"
        "The /start command does not grant consent or subscribe you to messages.\n"
        "You can withdraw any active consent from /consent."
    )
