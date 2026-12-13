"""Administrative commands for infrastructure and the public community catalog."""

import logging
from html import escape

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.filters.admin import AdminFilter
from app.models import AuditLog, Campaign, Community
from app.services.campaigns import (
    CampaignDomainError,
    create_campaign,
    get_campaign,
    list_campaigns,
    transition_campaign,
    verify_campaign_destination,
)
from app.services.communities import (
    CommunityCatalogError,
    create_community,
    list_communities,
    set_community_verification,
)
from app.services.campaigns import (
    CAMPAIGN_STATUSES,
    CampaignDomainError,
    create_campaign,
    get_campaign,
    list_campaigns,
    transition_campaign,
    verify_campaign_destination,
)


router = Router(name="admin")
logger = logging.getLogger(__name__)
CATALOG_PAGE_SIZE = 10
MAX_CATALOG_MESSAGE_LENGTH = 3500
CAMPAIGN_PAGE_SIZE = 10
MAX_CAMPAIGN_MESSAGE_LENGTH = 3500
CAMPAIGN_STATUSES = frozenset({"draft", "active", "paused", "archived"})
CATALOG_STATUSES = frozenset({"pending", "verified", "rejected"})
CAMPAIGN_PAGE_SIZE = 10
CAMPAIGN_ACTIVE_STATUSES = frozenset({"active", "paused", "archived"})


@router.message(Command("admin"), AdminFilter())
async def admin_panel(message: Message) -> None:
    await message.answer(
        "Admin access confirmed.\n"
        "V1 infrastructure is active; campaign management is metadata-only and does not send messages.\n"
        "Available catalog commands:\n"
        "/community_add — add public community metadata\n"
        "/community_list — browse catalog records\n"
        "/community_verify — review a catalog record\n"
        "Campaign commands:\n"
        "/campaign_create — create a draft for an operator-administered group/channel\n"
        "/campaigns — list campaign records\n"
        "/campaign_activate — verify permissions and mark a campaign active\n"
        "/campaign_pause and /campaign_archive — stop further campaign operations\n"
        "Activation does not send messages or create invite links.\n"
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
        entry = "\n\n" + "\n".join(entry_lines)
        if current_length + len(entry) > MAX_CATALOG_MESSAGE_LENGTH:
            omitted = True
            break
        lines.append(entry)
        current_length += len(entry)

    if omitted:
        lines.append("\nFurther records omitted; use a narrower filter or another page.")
    await message.answer("\n".join(lines))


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


@router.message(Command("campaign_create"), AdminFilter())
async def campaign_create_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    raw = command.args or ""
    if "|" not in raw:
        await message.answer(
            "Use: /campaign_create CAMPAIGN_NAME | NEGATIVE_GROUP_OR_CHANNEL_ID"
        )
        return

    name, raw_chat_id = (part.strip() for part in raw.split("|", maxsplit=1))
    try:
        target_chat_id = int(raw_chat_id)
    except ValueError:
        target_chat_id = 0

    actor_id = message.from_user.id if message.from_user else 0
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            async with session.begin():
                campaign = await create_campaign(
                    session,
                    name=name,
                    target_chat_id=target_chat_id,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=actor_id,
                        action="campaign.created",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )
    except CampaignDomainError as exc:
        await message.answer(f"Cannot create campaign: {escape(str(exc))}")
        return
    except Exception:
        logger.exception("Failed to create a campaign draft")
        await message.answer("Campaign operation failed. No record was created.")
        return

    await message.answer(
        "Campaign draft created.\n"
        f"ID: {campaign.id}\n"
        f"Name: {escape(campaign.name)}\n"
        f"Target group/channel ID: {campaign.target_chat_id}\n"
        "Status: draft\n"
        "No messages or invite links were created."
    )


@router.message(Command("campaign_list"), AdminFilter())
async def campaign_list_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    tokens = (command.args or "").split()
    if len(tokens) > 2:
        await message.answer(
            "Use: /campaign_list [draft|active|paused|archived] [PAGE]"
        )
        return

    status: str | None = None
    page = 1
    if tokens:
        if tokens[0].lower() in CAMPAIGN_STATUSES:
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
            campaigns = await list_campaigns(
                session,
                status=status,
                limit=CAMPAIGN_PAGE_SIZE,
                offset=(page - 1) * CAMPAIGN_PAGE_SIZE,
            )
    except CampaignDomainError as exc:
        await message.answer(escape(str(exc)))
        return
    except Exception:
        logger.exception("Failed to list campaigns")
        await message.answer("Campaign operation failed.")
        return

    if not campaigns:
        suffix = f" with status {status}" if status else ""
        await message.answer(f"No campaigns found{suffix}.")
        return

    lines = [f"<b>Campaigns — page {page}</b>"]
    current_length = len(lines[0])
    for campaign in campaigns:
        entry = (
            f"\n\n<b>#{campaign.id} {escape(campaign.name)}</b>\n"
            f"Target: {campaign.target_chat_id}\n"
            f"Purpose: campaign_updates\n"
            f"Status: {escape(campaign.status)}"
        )
        if current_length + len(entry) > 3500:
            lines.append("\nFurther records omitted; use a status filter or another page.")
            break
        lines.append(entry)
        current_length += len(entry)
    await message.answer("\n".join(lines))


@router.message(Command("campaign_status"), AdminFilter())
async def campaign_status_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
    bot: Bot,
) -> None:
    tokens = (command.args or "").split()
    if len(tokens) != 2:
        await message.answer(
            "Use: /campaign_status CAMPAIGN_ID active|paused|archived"
        )
        return

    try:
        campaign_id = int(tokens[0])
    except ValueError:
        campaign_id = 0
    target_status = tokens[1].lower()
    if campaign_id < 1:
        await message.answer("Campaign ID must be a positive integer.")
        return
    if target_status not in CAMPAIGN_ACTIVE_STATUSES:
        await message.answer("Status must be active, paused or archived.")
        return
    if message.from_user is None:
        await message.answer("A Telegram user account is required.")
        return

    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        # Read first, then perform Telegram API checks outside the write transaction.
        async with session_factory() as session:
            campaign_snapshot = await get_campaign(session, campaign_id=campaign_id)
            if campaign_snapshot is None:
                await message.answer("Campaign not found.")
                return
            target_chat_id = campaign_snapshot.target_chat_id
            previous_status = campaign_snapshot.status

        if previous_status == target_status:
            await message.answer(f"Campaign #{campaign_id} is already {target_status}.")
            return

        proof = None
        if target_status == "active":
            proof = await verify_campaign_destination(
                bot,
                target_chat_id=target_chat_id,
                actor_telegram_id=message.from_user.id,
            )

        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    await message.answer("Campaign not found.")
                    return
                current_status = campaign.status
                await transition_campaign(
                    session,
                    campaign,
                    new_status=target_status,
                    destination_proof=proof,
                )
                if campaign.status != current_status:
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action=f"campaign.status.{current_status}.{campaign.status}",
                            object_type="campaign",
                            object_id=str(campaign.id),
                        )
                    )
    except CampaignDomainError as exc:
        await message.answer(f"Campaign status was not changed: {escape(str(exc))}")
        return
    except Exception:
        logger.exception("Failed to change campaign lifecycle state")
        await message.answer("Campaign operation failed. The campaign status was not changed.")
        return

    await message.answer(
        f"Campaign #{campaign.id} status: {escape(campaign.status)}.\n"
        "This state change does not send messages or create invite links."
    )


@router.message(
    Command(commands={
        "community_add",
        "community_list",
        "community_verify",
        "campaign_create",
        "campaign_list",
        "campaign_status",
    })
)
async def catalog_admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. Community catalog commands are available to configured administrators only."
    )



def _parse_campaign_create_args(raw: str | None) -> tuple[str, int]:
    if not raw:
        raise CampaignDomainError(
            "Use: /campaign_create CAMPAIGN_NAME | NEGATIVE_GROUP_OR_CHANNEL_ID"
        )
    fields = [field.strip() for field in raw.split("|", maxsplit=1)]
    if len(fields) != 2 or not fields[0] or not fields[1]:
        raise CampaignDomainError(
            "Use: /campaign_create CAMPAIGN_NAME | NEGATIVE_GROUP_OR_CHANNEL_ID"
        )
    try:
        target_chat_id = int(fields[1])
    except ValueError as exc:
        raise CampaignDomainError("Target chat ID must be an integer.") from exc
    if target_chat_id >= 0:
        raise CampaignDomainError(
            "Use the negative Telegram ID of a group, supergroup or channel."
        )
    return fields[0], target_chat_id


def _parse_campaign_id(raw: str | None) -> int:
    if not raw:
        raise CampaignDomainError("A positive campaign ID is required.")
    try:
        campaign_id = int(raw.strip())
    except ValueError as exc:
        raise CampaignDomainError("Campaign ID must be a positive integer.") from exc
    if campaign_id <= 0:
        raise CampaignDomainError("Campaign ID must be a positive integer.")
    return campaign_id


@router.message(Command("campaign_create"), AdminFilter())
async def campaign_create_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        name, target_chat_id = _parse_campaign_create_args(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                campaign = await create_campaign(
                    session,
                    name=name,
                    target_chat_id=target_chat_id,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action="campaign.created",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )
    except CampaignDomainError as exc:
        await message.answer(f"Cannot create campaign: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not create campaign draft")
        await message.answer("Campaign draft could not be saved; no changes were committed.")
        return

    await message.answer(
        "Campaign draft created.\n"
        f"ID: {campaign.id}\n"
        f"Name: {escape(campaign.name)}\n"
        f"Target chat ID: {campaign.target_chat_id}\n"
        "Status: draft\n"
        "No messages or invite links have been sent or created."
    )


@router.message(Command("campaigns"), AdminFilter())
async def campaign_list_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    tokens = (command.args or "").split()
    if len(tokens) > 2:
        await message.answer(
            "Use: /campaigns [draft|active|paused|archived] [page]"
        )
        return

    status: str | None = None
    page = 1
    if tokens:
        if tokens[0].lower() in CAMPAIGN_STATUSES:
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
            campaigns = await list_campaigns(
                session,
                status=status,
                limit=CAMPAIGN_PAGE_SIZE,
                offset=(page - 1) * CAMPAIGN_PAGE_SIZE,
            )
    except CampaignDomainError as exc:
        await message.answer(escape(str(exc)))
        return
    except SQLAlchemyError:
        logger.exception("Could not list campaigns")
        await message.answer("Campaign list is temporarily unavailable.")
        return

    if not campaigns:
        suffix = f" with status {status}" if status else ""
        await message.answer(f"No campaign records found{suffix}.")
        return

    lines = [f"<b>Campaigns — page {page}</b>"]
    current_length = len(lines[0])
    omitted = False
    for campaign in campaigns:
        entry = (
            f"\n\n<b>#{campaign.id} {escape(campaign.name)}</b>"
            f"\nTarget: <code>{campaign.target_chat_id}</code>"
            f"\nStatus: {escape(campaign.status)}"
            f"\nDestination rights checked: "
            f"{'yes' if campaign.destination_verified_at else 'no'}"
        )
        if current_length + len(entry) > MAX_CAMPAIGN_MESSAGE_LENGTH:
            omitted = True
            break
        lines.append(entry)
        current_length += len(entry)

    if omitted:
        lines.append("\nFurther records omitted; use a status filter or another page.")
    await message.answer("\n".join(lines))


@router.message(Command("campaign_activate"), AdminFilter())
async def campaign_activate_handler(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db_engine: AsyncEngine,
) -> None:
    try:
        campaign_id = _parse_campaign_id(command.args)
    except CampaignDomainError as exc:
        await message.answer(escape(str(exc)))
        return

    if message.from_user is None:
        await message.answer("A Telegram administrator account is required.")
        return

    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            campaign = await get_campaign(session, campaign_id=campaign_id)
            if campaign is None:
                await message.answer("Campaign not found.")
                return
            target_chat_id = campaign.target_chat_id

        proof = await verify_campaign_destination(
            bot,
            target_chat_id=target_chat_id,
            actor_telegram_id=message.from_user.id,
        )

        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                previous_status = campaign.status
                await transition_campaign(
                    session,
                    campaign,
                    new_status="active",
                    destination_proof=proof,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id,
                        action=f"campaign.status.{previous_status}.active",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )
    except CampaignDomainError as exc:
        await message.answer(f"Campaign not activated: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not activate campaign")
        await message.answer("Campaign state was not changed; activation could not be saved.")
        return

    await message.answer(
        f"Campaign #{campaign.id} is active after a fresh Telegram permission check.\n"
        "This updates campaign state only. It does not send messages or create invite links."
    )


@router.message(Command("campaign_pause"), AdminFilter())
async def campaign_pause_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        campaign_id = _parse_campaign_id(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                previous_status = campaign.status
                await transition_campaign(
                    session,
                    campaign,
                    new_status="paused",
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action=f"campaign.status.{previous_status}.paused",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )
    except CampaignDomainError as exc:
        await message.answer(f"Campaign not paused: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not pause campaign")
        await message.answer("Campaign state was not changed; pause could not be saved.")
        return

    await message.answer(
        f"Campaign #{campaign.id} is paused. No messages or invite links were created."
    )


@router.message(Command("campaign_archive"), AdminFilter())
async def campaign_archive_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    try:
        campaign_id = _parse_campaign_id(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                previous_status = campaign.status
                await transition_campaign(
                    session,
                    campaign,
                    new_status="archived",
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=message.from_user.id if message.from_user else None,
                        action=f"campaign.status.{previous_status}.archived",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )
    except CampaignDomainError as exc:
        await message.answer(f"Campaign not archived: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not archive campaign")
        await message.answer("Campaign state was not changed; archive could not be saved.")
        return

    await message.answer(
        f"Campaign #{campaign.id} is archived and cannot be reactivated."
    )


@router.message(
    Command(
        commands={
            "campaign_create",
            "campaigns",
            "campaign_activate",
            "campaign_pause",
            "campaign_archive",
        }
    )
)
async def campaign_admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. Campaign management is available to configured administrators only."
    )
