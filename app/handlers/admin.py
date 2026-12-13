"""Administrative commands for infrastructure and the public community catalog."""

import logging
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.filters.admin import AdminFilter
from app.models import AuditLog, Community
from app.services.communities import (
    CommunityCatalogError,
    create_community,
    list_communities,
    set_community_verification,
)

router = Router(name="admin")
logger = logging.getLogger(__name__)
CATALOG_PAGE_SIZE = 10
MAX_CATALOG_MESSAGE_LENGTH = 3500
CATALOG_STATUSES = frozenset({"pending", "verified", "rejected"})


@router.message(Command("admin"), AdminFilter())
async def admin_panel(message: Message) -> None:
    await message.answer(
        "Admin access confirmed.\n"
        "V1 infrastructure is active; discovery and campaign controls are not enabled yet.\n"
        "Available catalog commands:\n"
        "/community_add — add public community metadata\n"
        "/community_list — browse catalog records\n"
        "/community_verify — review a catalog record\n"
        "No member lists or unsolicited messaging are collected or sent."
    )


@router.message(Command("admin"))
async def admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. This command is available to configured administrators only."
    )


def _parse_community_add_args(
    raw: str | None,
) -> tuple[str, str, str, str | None, str | None, str | None]:
    if not raw:
        raise CommunityCatalogError(
            "Use: /community_add type | public_url | title | category | language | description"
        )
    fields = [field.strip() for field in raw.split("|", maxsplit=5)]
    if len(fields) < 3 or not all(fields[:3]):
        raise CommunityCatalogError(
            "Use: /community_add type | public_url | title | category | language | description"
        )
    fields.extend([""] * (6 - len(fields)))
    community_type, public_url, title, category, language, description = fields
    return (
        community_type,
        public_url,
        title,
        category or None,
        language or None,
        description or None,
    )


@router.message(Command("community_add"), AdminFilter())
async def community_add_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        (
            community_type,
            public_url,
            title,
            category,
            language,
            description,
        ) = _parse_community_add_args(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                community = await create_community(
                    session,
                    title=title,
                    public_url=public_url,
                    community_type=community_type,
                    category=category,
                    language=language,
                    description=description,
                    source="admin_manual",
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
        await message.answer(f"Cannot add community: {escape(str(exc))}")
        return
    except Exception:
        logger.exception("Failed to add a public community to the catalog")
        await message.answer("Catalog operation failed. No record was created.")
        return

    await message.answer(
        "Community added for review.\n"
        f"ID: {community.id}\n"
        f"Title: {escape(community.title)}\n"
        f"Public URL: {escape(community.public_url)}\n"
        "Status: pending"
    )


@router.message(Command("community_list"), AdminFilter())
async def community_list_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    tokens = (command.args or "").split()
    if len(tokens) > 2:
        await message.answer("Use: /community_list [pending|verified|rejected] [page]")
        return

    status: str | None = None
    page = 1
    if tokens:
        if tokens[0].lower() in CATALOG_STATUSES:
            status = tokens[0].lower()
            if len(tokens) == 2:
                try:
                    page = int(tokens[1])
                except ValueError:
                    page = 0
        elif len(tokens) == 1:
            try:
                page = int(tokens[0])
            except ValueError:
                page = 0
        else:
            page = 0

    if page < 1:
        await message.answer("Page must be a positive integer.")
        return

    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            communities = await list_communities(
                session,
                verification_status=status,
                limit=CATALOG_PAGE_SIZE,
                offset=(page - 1) * CATALOG_PAGE_SIZE,
            )
    except CommunityCatalogError as exc:
        await message.answer(escape(str(exc)))
        return
    except Exception:
        logger.exception("Failed to list public community catalog records")
        await message.answer("Catalog operation failed.")
        return

    if not communities:
        suffix = f" with status {status}" if status else ""
        await message.answer(f"No catalog records found{suffix}.")
        return

    lines = [f"<b>Public community catalog — page {page}</b>"]
    current_length = len(lines[0])
    omitted = False
    for community in communities:
        safe_url = escape(community.public_url, quote=True)
        entry_lines = [
            f"<b>#{community.id} {escape(community.title)}</b>",
            f'<a href="{safe_url}">{escape(community.public_url)}</a>',
            f"Type: {escape(community.community_type)} · "
            f"Status: {escape(community.verification_status)}",
        ]
        if community.category:
            entry_lines.append(f"Category: {escape(community.category)}")
        if community.language:
            entry_lines.append(f"Language: {escape(community.language)}")
        entry = "\\n\\n" + "\\n".join(entry_lines)
        if current_length + len(entry) > MAX_CATALOG_MESSAGE_LENGTH:
            omitted = True
            break
        lines.append(entry)
        current_length += len(entry)

    if omitted:
        lines.append("\\nFurther records omitted; use a narrower filter or another page.")
    await message.answer("\\n".join(lines))


@router.message(Command("community_verify"), AdminFilter())
async def community_verify_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    tokens = (command.args or "").split(maxsplit=2)
    if len(tokens) < 2 or len(tokens) > 3:
        await message.answer(
            "Use: /community_verify id pending|verified|rejected [public_evidence_url]"
        )
        return

    try:
        community_id = int(tokens[0])
    except ValueError:
        community_id = 0
    status = tokens[1].lower()
    evidence_url = tokens[2] if len(tokens) == 3 else None
    if community_id < 1:
        await message.answer("Community ID must be a positive integer.")
        return
    if status == "pending" and evidence_url is not None:
        await message.answer("The pending status does not accept an evidence URL.")
        return

    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            async with session.begin():
                community = await session.get(Community, community_id)
                if community is None:
                    await message.answer("Community record not found.")
                    return
                previous_status = community.verification_status
                await set_community_verification(
                    session,
                    community,
                    status=status,
                    evidence_url=evidence_url,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action=f"community.verification.{previous_status}.{community.verification_status}",
                        object_type="community",
                        object_id=str(community.id),
                    )
                )
    except CommunityCatalogError as exc:
        await message.answer(f"Verification rejected: {escape(str(exc))}")
        return
    except Exception:
        logger.exception("Failed to update public community verification")
        await message.answer("Catalog operation failed. The verification state was not changed.")
        return

    await message.answer(
        f"Community #{community.id} verification status: "
        f"{escape(community.verification_status)}."
    )


@router.message(Command(commands={"community_add", "community_list", "community_verify"}))
async def catalog_admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. Community catalog commands are available to configured administrators only."
    )
