"""Administrator controls for allowlisted public feed discovery."""

import logging
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.config import get_settings
from app.filters.admin import AdminFilter
from app.services.discovery import (
    DiscoveryDomainError,
    add_discovery_source,
    list_discovery_sources,
    scan_discovery_source,
    set_discovery_source_enabled,
)

router = Router(name="discovery")
logger = logging.getLogger(__name__)


def _parse_source_add(raw: str | None) -> tuple[str, str]:
    fields = [part.strip() for part in (raw or "").split("|", maxsplit=1)]
    if len(fields) != 2 or not all(fields):
        raise DiscoveryDomainError("Use: /source_add LABEL | HTTPS_FEED_URL")
    return fields[0], fields[1]


def _parse_source_id(raw: str | None) -> int:
    try:
        source_id = int((raw or "").strip())
    except ValueError as exc:
        raise DiscoveryDomainError("Source ID must be a positive integer.") from exc
    if source_id <= 0:
        raise DiscoveryDomainError("Source ID must be a positive integer.")
    return source_id


@router.message(Command("source_add"), AdminFilter())
async def source_add_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    try:
        label, feed_url = _parse_source_add(command.args)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                source = await add_discovery_source(
                    session,
                    label=label,
                    feed_url=feed_url,
                    allowed_hosts=get_settings().discovery_allowed_host_set,
                )
    except DiscoveryDomainError as exc:
        await message.answer(escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not register discovery source")
        await message.answer("Feed source could not be saved.")
        return
    await message.answer(
        f"Feed source registered. ID: {source.id}\n"
        f"Label: {escape(source.label)}\nHost: {escape(source.host)}"
    )


@router.message(Command("sources"), AdminFilter())
async def sources_list_handler(message: Message, db_engine: AsyncEngine) -> None:
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            sources = await list_discovery_sources(session)
    except SQLAlchemyError:
        logger.exception("Could not list discovery sources")
        await message.answer("Discovery source list is temporarily unavailable.")
        return
    if not sources:
        await message.answer("No public feed sources are registered.")
        return
    lines = ["<b>Approved public feed sources</b>"]
    for source in sources:
        status = "enabled" if source.enabled else "disabled"
        checked = source.last_checked_at.isoformat() if source.last_checked_at else "never"
        lines.append(
            f"#{source.id} {escape(source.label)} · {status}\n"
            f"Host: {escape(source.host)} · Last scan: {escape(checked)} · "
            f"Imported: {source.last_imported_count}"
        )
        if source.last_error:
            lines.append(f"Last error: {escape(source.last_error[:200])}")
    await message.answer("\n\n".join(lines))


@router.message(Command("source_scan"), AdminFilter())
async def source_scan_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    try:
        source_id = _parse_source_id(command.args)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        result = await scan_discovery_source(
            factory,
            source_id=source_id,
            allowed_hosts=get_settings().discovery_allowed_host_set,
        )
    except DiscoveryDomainError as exc:
        await message.answer(f"Feed scan failed: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not scan public discovery feed")
        await message.answer("Feed scan failed due to a database error.")
        return
    await message.answer(
        f"Feed scan completed for source #{source_id}.\n"
        f"Valid public links: {result.discovered}\n"
        f"New pending catalog records: {result.imported}\n"
        f"Duplicates: {result.duplicates}\n"
        f"Rejected records: {result.rejected}\n"
        "All imported communities remain pending human verification."
    )


@router.message(Command("source_disable"), AdminFilter())
async def source_disable_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    try:
        source_id = _parse_source_id(command.args)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                source = await set_discovery_source_enabled(
                    session, source_id=source_id, enabled=False
                )
    except DiscoveryDomainError as exc:
        await message.answer(escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not disable discovery source")
        await message.answer("Feed source could not be disabled.")
        return
    await message.answer(f"Feed source #{source.id} is disabled.")


@router.message(Command("source_enable"), AdminFilter())
async def source_enable_handler(
    message: Message, command: CommandObject, db_engine: AsyncEngine
) -> None:
    try:
        source_id = _parse_source_id(command.args)
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                source = await set_discovery_source_enabled(
                    session, source_id=source_id, enabled=True
                )
    except DiscoveryDomainError as exc:
        await message.answer(escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not enable discovery source")
        await message.answer("Feed source could not be enabled.")
        return
    await message.answer(f"Feed source #{source.id} is enabled.")


@router.message(Command(commands={
    "source_add", "sources", "source_scan", "source_disable", "source_enable"
}))
async def discovery_admin_denied(message: Message) -> None:
    await message.answer("Access denied. Public feed discovery is administrator-only.")
