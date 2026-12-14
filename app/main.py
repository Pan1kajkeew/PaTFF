"""Application entry point."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import get_settings
from app.db import build_engine, initialize_database
from app.handlers.admin import router as admin_router
from app.handlers.consent import router as consent_router
from app.handlers.discovery import router as discovery_router
from app.handlers.general import router as general_router
from app.handlers.interests import router as interests_router
from app.handlers.segments import router as segments_router
from app.handlers.start import router as start_router
from app.services.discovery_scheduler import run_discovery_scheduler


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    engine = build_engine(settings.database_url)
    bot: Bot | None = None
    discovery_task: asyncio.Task[None] | None = None

    try:
        await initialize_database(engine)
        if settings.discovery_allowed_host_set:
            discovery_task = asyncio.create_task(
                run_discovery_scheduler(
                    async_sessionmaker(engine, expire_on_commit=False),
                    allowed_hosts=settings.discovery_allowed_host_set,
                    interval_seconds=settings.discovery_scan_interval_seconds,
                ),
                name="public-feed-discovery",
            )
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
        if discovery_task is not None:
            discovery_task.cancel()
            await asyncio.gather(discovery_task, return_exceptions=True)
        if bot is not None:
            await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
