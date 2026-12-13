"""Admin-only commands for reviewing the public community catalog."""

import html
import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.filters.admin import AdminFilter
from app.models import AuditLog, Community
from app.services.communities import (
    CommunityCatalogError,
    create_community,
    list_communities,
    set_community_verification,
)

router = Router(name="catalog")
logger = logging.getLogger(__name__)

MAX_LIST_ITEMS = 20
MAX_MESSAGE_LENGTH = 3500


def _parse_community_add_args(raw_args: str | None) -> dict[str, str | None]:
    """Parse: TYPE URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION."""
    if not raw_args:
        raise CommunityCatalogError(
            "Usage: /community_add channel https://t.me/name | Title | category | ru | description"
        )

    parts = raw_args.split("|")
    if len(parts) < 2 or len(parts) > 5:
        raise CommunityCatalogError(
            "Use: /community_add TYPE PUBLIC_URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION"
        )

    header = parts[0].strip().split(maxsplit=1)
    if len(header) != 2:
        raise CommunityCatalogError(
            "Use: /community_add TYPE PUBLIC_URL | TITLE | CATEGORY | LANGUAGE | DESCRIPTION"
        )

    title = parts[1].strip()
    if not title:
        raise CommunityCatalogError("Community title is required.")

    optional_values = [value.strip() or None for value in parts[2:]]
    optional_values.extend([None] * (3 - len(optional_values)))

    return {
        "community_type": header[0],
        "public_url": header[1],
        "title": title,
        "category": optional_values[0],
        "language": optional_values[1],
        "description": optional_values[2],
    }


def _parse_verification_args(raw_args: str | None) -> tuple[int, str, str | None]:
    """Parse: COMMUNITY_ID verified|rejected EVIDENCE_URL or COMMUNITY_ID pending."""
    if not raw_args:
        raise CommunityCatalogError(
            "Use: /community_verify ID verified|rejected PUBLIC_EVIDENCE_URL, or ID pending"
        )

    parts = raw_args.split(maxsplit=2)
    if len(parts) not in {2, 3}:
        raise CommunityCatalogError(
            "Use: /community_verify ID verified|rejected PUBLIC_EVIDENCE_URL, or ID pending"
        )

    try:
        community_id = int(parts[0])
    except ValueError as exc:
        raise CommunityCatalogError("Community ID must be a positive integer.") from exc
    if community_id <= 0:
        raise CommunityCatalogError("Community ID must be a positive integer.")

    status = parts[1].lower()
    evidence_url = parts[2] if len(parts) == 3 else None
    if status in {"verified", "rejected"} and evidence_url is None:
        raise CommunityCatalogError("A public evidence URL is required for this decision.")
    if status == "pending" and evidence_url is not None:
        raise CommunityCatalogError("Do not provide an evidence URL when reopening a record.")
    return community_id, status, evidence_url


def _format_community_list(items: list[Community], status: str | None) -> str:
    heading = "Public community catalog"
    if status:
        heading += f" — {html.escape(status)}"
    if not items:
        return f"{heading}\nNo matching public communities."

    lines = [heading]
    for item in items:
        entry = (
            f"\n\n#{item.id} — {html.escape(item.title)}"
            f"\n{html.escape(item.public_url)}"
            f"\n{item.community_type} / {item.verification_status}"
        )
        if item.category:
            entry += f" / {html.escape(item.category)}"
        if len("\n".join(lines)) + len(entry) > MAX_MESSAGE_LENGTH:
            lines.append("\nFurther records omitted; use a narrower status filter.")
            break
        lines.append(entry)

    return "\n".join(lines)


@router.message(Command("communities"), AdminFilter())
async def communities_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    status = command.args.strip().lower() if command.args else None
    try:
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            items = await list_communities(
                session,
                verification_status=status,
                limit=MAX_LIST_ITEMS,
            )
    except CommunityCatalogError as exc:
        await message.answer(html.escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not list community catalog")
        await message.answer("Catalog is temporarily unavailable.")
        return

    await message.answer(_format_community_list(items, status))


@router.message(Command("community_add"), AdminFilter())
async def community_add_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        values = _parse_community_add_args(command.args)
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            async with session.begin():
                community = await create_community(
                    session,
                    title=values["title"] or "",
                    public_url=values["public_url"] or "",
                    community_type=values["community_type"] or "",
                    category=values["category"],
                    language=values["language"],
                    description=values["description"],
                    source="manual",
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action="community.created",
                        object_type="community",
                        object_id=str(community.id),
                    )
                )
    except CommunityCatalogError as exc:
        await message.answer(html.escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not create public community catalog record")
        await message.answer("Community could not be saved. No catalog changes were committed.")
        return

    await message.answer(
        "Community added for review.\n"
        f"ID: {community.id}\n"
        f"Title: {html.escape(community.title)}\n"
        f"Public URL: {html.escape(community.public_url)}\n"
        "Status: pending"
    )


@router.message(Command("community_verify"), AdminFilter())
async def community_verify_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        community_id, status, evidence_url = _parse_verification_args(command.args)
        async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
            async with session.begin():
                community = await session.get(Community, community_id)
                if community is None:
                    raise CommunityCatalogError("Community record was not found.")
                await set_community_verification(
                    session,
                    community,
                    status=status,
                    evidence_url=evidence_url,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action=f"community.verification_{status}",
                        object_type="community",
                        object_id=str(community.id),
                    )
                )
    except CommunityCatalogError as exc:
        await message.answer(html.escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not update community verification state")
        await message.answer(
            "Verification could not be saved. No catalog changes were committed."
        )
        return

    await message.answer(
        f"Community #{community.id} verification status: {html.escape(community.verification_status)}."
    )


@router.message(Command("communities"))
@router.message(Command("community_add"))
@router.message(Command("community_verify"))
async def catalog_access_denied(message: Message) -> None:
    await message.answer(
        "Access denied. Public catalog management is available to configured administrators only."
    )
