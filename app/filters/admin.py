"""Admin-only filter based on numeric Telegram user IDs."""
from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

from app.config import get_settings


class AdminFilter(BaseFilter):
    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        if user is None:
            return False
        return user.id in get_settings().admin_id_set
