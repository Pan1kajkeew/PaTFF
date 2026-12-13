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
    CAMPAIGN_STATUSES,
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
from app.services.invites import (
    DEFAULT_INVITE_EXPIRY_HOURS,
    InviteLinkDomainError,
    create_campaign_invite_link,
    invite_link_status,
    list_campaign_invite_links,
    revoke_campaign_invite_link,
    revoke_open_campaign_invite_links,
)
from app.services.invites import (
    InviteLinkDomainError,
    revoke_open_campaign_invite_links,
)

router = Router(name="admin")
logger = logging.getLogger(__name__)
CATALOG_PAGE_SIZE = 10
MAX_CATALOG_MESSAGE_LENGTH = 3500
CAMPAIGN_PAGE_SIZE = 10
MAX_CAMPAIGN_MESSAGE_LENGTH = 3500
INVITE_LINK_PAGE_SIZE = 10
MAX_INVITE_LINK_MESSAGE_LENGTH = 3500
CATALOG_STATUSES = frozenset({"pending", "verified", "rejected"})


@router.message(Command("admin"), AdminFilter())
async def admin_panel(message: Message) -> None:
    await message.answer(
        "Admin access confirmed.\n"
        "V1 infrastructure is active; campaign management is metadata-only "
        "and does not send messages.\n"
        "Available catalog commands:\n"
        "/community_add — add public community metadata\n"
        "/community_list — browse catalog records\n"
        "/community_verify — review a catalog record\n"
        "Campaign commands:\n"
        "/campaign_create — create a draft for an operator-administered group/channel\n"
        "/campaigns — list campaign records\n"
        "/campaign_activate — verify permissions and mark a campaign active\n"
        "/campaign_pause and /campaign_archive — revoke active links and stop campaign operations\n"
        "Invite-link commands:\n"
        "/invite_create — create an expiring join-request link for an active campaign\n"
        "/invite_list — list links for a campaign\n"
        "/invite_revoke — revoke one link\n"
        "Links are created only for destinations you administer and are not sent to users by the bot.\n"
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


@router.message(
    Command(commands={"community_add", "community_list", "community_verify"})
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
            if campaign.status == "active":
                await message.answer(f"Campaign #{campaign_id} is already active.")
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
                if campaign.status != previous_status:
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action=f"campaign.status.{previous_status}.{campaign.status}",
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
        f"Campaign #{campaign.id} is active after a fresh Telegram permission check.\n"async def _stop_campaign_and_revoke_invites(
    *,
    campaign_id: int,
    actor_telegram_id: int,
    final_status: str,
    bot: Bot,
    session_factory: async_sessionmaker,
) -> tuple[Campaign, int]:
    """Gate invite creation, revoke open links, then finalize pause/archive."""
    if final_status not in {"paused", "archived"}:
        raise CampaignDomainError("Unsupported campaign stop target.")

    staging_status = "pausing" if final_status == "paused" else "archiving"

    async with session_factory() as session:
        async with session.begin():
            campaign = await get_campaign(session, campaign_id=campaign_id)
            if campaign is None:
                raise CampaignDomainError("Campaign not found.")
            if campaign.status == final_status:
                return campaign, 0

            previous_status = campaign.status
            if previous_status != staging_status:
                await transition_campaign(
                    session,
                    campaign,
                    new_status=staging_status,
                )
                session.add(
                    AuditLog(
                        actor_telegram_id=actor_telegram_id,
                        action=f"campaign.status.{previous_status}.{staging_status}",
                        object_type="campaign",
                        object_id=str(campaign.id),
                    )
                )

    revoked_count = await revoke_open_campaign_invite_links(
        bot,
        session_factory,
        campaign_id=campaign_id,
        actor_telegram_id=actor_telegram_id,
    )

    async with session_factory() as session:
        async with session.begin():
            campaign = await get_campaign(session, campaign_id=campaign_id)
            if campaign is None:
                raise CampaignDomainError("Campaign not found.")
            if campaign.status == final_status:
                return campaign, revoked_count
            if campaign.status != staging_status:
                raise CampaignDomainError(
                    "Campaign state changed during invite-link cleanup. "
                    "Review the current campaign status before retrying."
                )

            await transition_campaign(
                session,
                campaign,
                new_status=final_status,
            )
            session.add(
                AuditLog(
                    actor_telegram_id=actor_telegram_id,
                    action=f"campaign.status.{staging_status}.{final_status}",
                    object_type="campaign",
                    object_id=str(campaign.id),
                )
            )
            return campaign, revoked_count


@router.message(Command("campaign_pause"), AdminFilter())
async def campaign_pause_handler(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db_engine: AsyncEngine,
) -> None:
    try:
        campaign_id = _parse_campaign_id(command.args)
        if message.from_user is None:
            raise CampaignDomainError("A Telegram administrator account is required.")

        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                if campaign.status == "paused":
                    await message.answer(f"Campaign #{campaign_id} is already paused.")
                    return
                if campaign.status == "active":
                    previous_status = campaign.status
                    await transition_campaign(
                        session,
                        campaign,
                        new_status="pausing",
                    )
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action=f"campaign.status.{previous_status}.pausing",
                            object_type="campaign",
                            object_id=str(campaign.id),
                        )
                    )
                elif campaign.status != "pausing":
                    raise CampaignDomainError(
                        "Only active or already-pausing campaigns can be paused."
                    )

        revoked_count = await revoke_open_campaign_invite_links(
            bot,
            session_factory,
            campaign_id=campaign_id,
            actor_telegram_id=message.from_user.id,
        )

        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                if campaign.status == "pausing":
                    await transition_campaign(
                        session,
                        campaign,
                        new_status="paused",
                    )
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action="campaign.status.pausing.paused",
                            object_type="campaign",
                            object_id=str(campaign.id),
                        )
                    )
                elif campaign.status != "paused":
                    raise CampaignDomainError(
                        "Campaign state changed during invite-link cleanup; retry the pause."
                    )
    except (CampaignDomainError, InviteLinkDomainError) as exc:
        await message.answer(
            "Campaign remains in its stopping state until all usable invite links are "
            f"revoked. Correct the Telegram permissions and run /campaign_pause again. "
            f"Details: {escape(str(exc))}"
        )
        return
    except SQLAlchemyError:
        logger.exception("Could not complete campaign pause")
        await message.answer(
            "Campaign pause is not complete. Check the current state and retry "
            "/campaign_pause; any remaining active invite links must be revoked."
        )
        return

    await message.answer(
        f"Campaign #{campaign_id} is paused. "
        f"Revoked active invite links: {revoked_count}. "
        "No user messages were sent."
    )


@router.message(Command("campaign_archive"), AdminFilter())
async def campaign_archive_handler(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db_engine: AsyncEngine,
) -> None:
    try:
        campaign_id = _parse_campaign_id(command.args)
        if message.from_user is None:
            raise CampaignDomainError("A Telegram administrator account is required.")

        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                if campaign.status == "archived":
                    await message.answer(f"Campaign #{campaign_id} is already archived.")
                    return
                if campaign.status != "archiving":
                    previous_status = campaign.status
                    await transition_campaign(
                        session,
                        campaign,
                        new_status="archiving",
                    )
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action=f"campaign.status.{previous_status}.archiving",
                            object_type="campaign",
                            object_id=str(campaign.id),
                        )
                    )

        revoked_count = await revoke_open_campaign_invite_links(
            bot,
            session_factory,
            campaign_id=campaign_id,
            actor_telegram_id=message.from_user.id,
        )

        async with session_factory() as session:
            async with session.begin():
                campaign = await get_campaign(session, campaign_id=campaign_id)
                if campaign is None:
                    raise CampaignDomainError("Campaign not found.")
                if campaign.status == "archiving":
                    await transition_campaign(
                        session,
                        campaign,
                        new_status="archived",
                    )
                    session.add(
                        AuditLog(
                            actor_telegram_id=message.from_user.id,
                            action="campaign.status.archiving.archived",
                            object_type="campaign",
                            object_id=str(campaign.id),
                        )
                    )
                elif campaign.status != "archived":
                    raise CampaignDomainError(
                        "Campaign state changed during invite-link cleanup; retry the archive."
                    )
    except (CampaignDomainError, InviteLinkDomainError) as exc:
        await message.answer(
            "Campaign remains in its stopping state until all usable invite links are "
            f"revoked. Correct the Telegram permissions and run /campaign_archive again. "
            f"Details: {escape(str(exc))}"
        )
        return
    except SQLAlchemyError:
        logger.exception("Could not complete campaign archive")
        await message.answer(
            "Campaign archive is not complete. Check the current state and retry "
            "/campaign_archive; any remaining active invite links must be revoked."
        )
        return

    await message.answer(
        f"Campaign #{campaign_id} is archived and cannot be reactivated. "
        f"Revoked active invite links: {revoked_count}."
    )


def _parse_invite_create_args(raw: str | None) -> tuple[int, str, int]:
    if not raw:
        raise InviteLinkDomainError(
            "Use: /invite_create CAMPAIGN_ID | NAME | EXPIRY_HOURS"
        )
    fields = [field.strip() for field in raw.split("|", maxsplit=2)]
    if len(fields) not in {2, 3} or not fields[0] or not fields[1]:
        raise InviteLinkDomainError(
            "Use: /invite_create CAMPAIGN_ID | NAME | EXPIRY_HOURS"
        )
    campaign_id = _parse_campaign_id(fields[0])
    expiry_hours = DEFAULT_INVITE_EXPIRY_HOURS
    if len(fields) == 3:
        try:
            expiry_hours = int(fields[2])
        except ValueError as exc:
            raise InviteLinkDomainError("Expiry must be a whole number of hours.") from exc
    return campaign_id, fields[1], expiry_hours


@router.message(Command("invite_create"), AdminFilter())
async def invite_create_handler(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db_engine: AsyncEngine,
) -> None:
    try:
        if message.from_user is None:
            raise InviteLinkDomainError("A Telegram administrator account is required.")
        campaign_id, name, expiry_hours = _parse_invite_create_args(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        link = await create_campaign_invite_link(
            bot,
            session_factory,
            campaign_id=campaign_id,
            actor_telegram_id=message.from_user.id,
            name=name,
            expires_in_hours=expiry_hours,
            creates_join_request=True,
        )
    except (InviteLinkDomainError, CampaignDomainError) as exc:
        await message.answer(f"Invite link not created: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not create campaign invite link")
        await message.answer("Invite link could not be saved; no link should be distributed.")
        return

    await message.answer(
        f"Invite link created for campaign #{link.campaign_id}.\n"
        f"Link ID: {link.id}\n"
        f"Name: {escape(link.name)}\n"
        f"Expires: {escape(link.expire_at.isoformat() if link.expire_at else 'unknown')}\n"
        "Join requests are enabled; an administrator must approve each request.\n"
        f"<code>{escape(link.invite_url)}</code>\n"
        "Share only with people who explicitly asked to join. The bot does not send it to users."
    )


@router.message(Command("invite_list"), AdminFilter())
async def invite_list_handler(
    message: Message,
    command: CommandObject,
    db_engine: AsyncEngine,
) -> None:
    tokens = (command.args or "").split()
    if not 1 <= len(tokens) <= 2:
        await message.answer("Use: /invite_list CAMPAIGN_ID [PAGE]")
        return
    try:
        campaign_id = _parse_campaign_id(tokens[0])
        page = int(tokens[1]) if len(tokens) == 2 else 1
        if page < 1:
            raise InviteLinkDomainError("Page must be a positive integer.")
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with session_factory() as session:
            campaign = await get_campaign(session, campaign_id=campaign_id)
            if campaign is None:
                raise InviteLinkDomainError("Campaign not found.")
            links = await list_campaign_invite_links(
                session,
                campaign_id=campaign_id,
                limit=INVITE_LINK_PAGE_SIZE,
                offset=(page - 1) * INVITE_LINK_PAGE_SIZE,
            )
    except (InviteLinkDomainError, CampaignDomainError, ValueError) as exc:
        await message.answer(f"Invite links unavailable: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not list campaign invite links")
        await message.answer("Invite link list is temporarily unavailable.")
        return

    if not links:
        await message.answer(f"No invite links found for campaign #{campaign_id}.")
        return

    output = [f"<b>Invite links — campaign #{campaign_id}, page {page}</b>"]
    current_length = len(output[0])
    omitted = False
    for link in links:
        entry = (
            f"\n\n<b>#{link.id} {escape(link.name)}</b>"
            f"\nStatus: {invite_link_status(link)}"
            f"\nCreated by: {link.created_by_telegram_id or 'legacy / unknown'}"
            f"\nURL: <code>{escape(link.invite_url)}</code>"
        )
        if current_length + len(entry) > MAX_INVITE_LINK_MESSAGE_LENGTH:
            omitted = True
            break
        output.append(entry)
        current_length += len(entry)
    if omitted:
        output.append("\nFurther links omitted; request another page.")
    await message.answer("\n".join(output))


@router.message(Command("invite_revoke"), AdminFilter())
async def invite_revoke_handler(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db_engine: AsyncEngine,
) -> None:
    try:
        if message.from_user is None:
            raise InviteLinkDomainError("A Telegram administrator account is required.")
        invite_link_id = _parse_campaign_id(command.args)
        session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
        result = await revoke_campaign_invite_link(
            bot,
            session_factory,
            invite_link_id=invite_link_id,
            actor_telegram_id=message.from_user.id,
        )
    except (InviteLinkDomainError, CampaignDomainError) as exc:
        await message.answer(f"Invite link not revoked: {escape(str(exc))}")
        return
    except SQLAlchemyError:
        logger.exception("Could not revoke campaign invite link")
        await message.answer("Invite link revocation could not be confirmed or stored.")
        return

    await message.answer(
        f"Invite link #{result.id} status: {result.status}."
        + (" The link is no longer usable." if result.status == "revoked" else "")
    )


@router.message(
    Command(
        commands={
            "campaign_create",
            "campaigns",
            "campaign_activate",
            "campaign_pause",
            "campaign_archive",
            "invite_create",
            "invite_list",
            "invite_revoke",
        }
    )
)
async def campaign_admin_denied(message: Message) -> None:
    await message.answer(
        "Access denied. Campaign and invite-link management is available to configured "
        "administrators only."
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
