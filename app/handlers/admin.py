"""Administrative commands."""
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.filters.admin import AdminFilter

router = Router(name="admin")


@router.message(Command("admin"), AdminFilter())
async def admin_panel(message: Message) -> None:
    await message.answer(
        "Admin access confirmed.\n"
        "V1 infrastructure is active; discovery and campaign controls are not enabled yet."
    )


@router.message(Command("admin"))
async def admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. This command is available to configured administrators only."
    )
