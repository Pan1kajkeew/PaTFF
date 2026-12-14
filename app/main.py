"""Application entry point."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import get_settings
from app.db import build_engine, initialize_database
from app.handlers.admin import router as admin_router
from app.handlers.consent import router as consent_router
from app.handlers.discovery import router as discovery_router
from app.handlers.general import router as general_router
from app.handlers.interests import router as interests_router
from app.handlers.segments import router as segments_router
from app.handlers.start import router as start_router


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    engine = build_engine(settings.database_url)
    bot: Bot | None = None

    try:
        await initialize_database(engine)
        bot = Bot(
            token=settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        dispatcher = Dispatcher()
        dispatcher.include_router(start_router)
        dispatcher.include_router(consent_router)
        dispatcher.include_router(interests_router)
        dispatcher.include_router(discovery_router)
        dispatcher.include_router(segments_router)
        dispatcher.include_router(admin_router)
        dispatcher.include_router(general_router)

        await dispatcher.start_polling(bot, db_engine=engine)
    finally:
        if bot is not None:
            await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
