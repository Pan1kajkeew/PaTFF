"""Consent-first campaign invite link lifecycle using Telegram Bot API."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AuditLog, Campaign, InviteLink
from app.services.campaigns import CampaignDomainError, verify_campaign_destination

logger = logging.getLogger(__name__)

DEFAULT_INVITE_EXPIRY_HOURS = 72
MAX_INVITE_EXPIRY_HOURS = 8760
MAX_INVITE_LINK_NAME_LENGTH = 32
INVITE_LINK_PAGE_SIZE = 10


class InviteLinkDomainError(ValueError):
    """Raised when an invite-link operation violates the campaign contract."""


@dataclass(frozen=True, slots=True)
class InviteLinkSummary:
    id: int
    campaign_id: int
    name: str
    invite_url: str
    status: str
    creates_join_request: bool
    expire_at: datetime | None
    revoked_at: datetime | None


def invite_link_status(
    invite_link: InviteLink,
    *,
    now: datetime | None = None,
) -> str:
    """Calculate link state without mutating historical Telegram link data."""
    current_time = now or datetime.now(UTC)
    if invite_link.revoked_at is not None:
        return "revoked"
    if invite_link.expire_at is not None:
        expiry = invite_link.expire_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if expiry <= current_time:
            return "expired"
    return "active"


def _validate_positive_id(value: int, field: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise InviteLinkDomainError(f"{field} must be a positive integer.")


def _validate_invite_options(
    *,
    name: str,
    expires_in_hours: int,
    creates_join_request: bool,
) -> tuple[str, datetime, int]:
    if not isinstance(name, str):
        raise InviteLinkDomainError("Invite link name must be text.")
    normalized_name = name.strip()
    if not normalized_name or len(normalized_name) > MAX_INVITE_LINK_NAME_LENGTH:
        raise InviteLinkDomainError(
            f"Invite link name must contain 1 to {MAX_INVITE_LINK_NAME_LENGTH} characters."
        )
    if (
        isinstance(expires_in_hours, bool)
        or not isinstance(expires_in_hours, int)
        or not 1 <= expires_in_hours <= MAX_INVITE_EXPIRY_HOURS
    ):
        raise InviteLinkDomainError(
            f"Invite expiry must be an integer from 1 to {MAX_INVITE_EXPIRY_HOURS} hours."
        )
    if not isinstance(creates_join_request, bool):
        raise InviteLinkDomainError("Join-request mode must be a boolean.")

    expire_at = datetime.now(UTC) + timedelta(hours=expires_in_hours)
    return normalized_name, expire_at, int(expire_at.timestamp())


async def create_campaign_invite_link(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    campaign_id: int,
    actor_telegram_id: int,
    name: str,
    expires_in_hours: int = DEFAULT_INVITE_EXPIRY_HOURS,
    creates_join_request: bool = True,
) -> InviteLink:
    """Create an additional link for an active campaign and persist it safely.

    Telegram creates the external link first. The campaign is then re-read in a
    write transaction before persisting it. If the campaign stopped being active
    or persistence fails, the new Telegram link is revoked as compensation.
    """
    _validate_positive_id(campaign_id, "Campaign ID")
    _validate_positive_id(actor_telegram_id, "Telegram administrator ID")
    normalized_name, requested_expiry, expire_timestamp = _validate_invite_options(
        name=name,
        expires_in_hours=expires_in_hours,
        creates_join_request=creates_join_request,
    )

    async with session_factory() as session:
        campaign = await session.get(Campaign, campaign_id)
        if campaign is None:
            raise InviteLinkDomainError("Campaign not found.")
        if campaign.status != "active":
            raise InviteLinkDomainError(
                "Invite links can only be created for an active campaign."
            )
        target_chat_id = campaign.target_chat_id

    try:
        proof = await verify_campaign_destination(
            bot,
            target_chat_id=target_chat_id,
            actor_telegram_id=actor_telegram_id,
        )
    except CampaignDomainError as exc:
        raise InviteLinkDomainError(str(exc)) from exc

    if (
        proof.target_chat_id != target_chat_id
        or proof.actor_telegram_id != actor_telegram_id
    ):
        raise InviteLinkDomainError(
            "Telegram permission proof does not match the requested campaign."
        )

    try:
        telegram_link = await bot.create_chat_invite_link(
            chat_id=target_chat_id,
            name=normalized_name,
            expire_date=expire_timestamp,
            creates_join_request=creates_join_request,
        )
    except TelegramAPIError as exc:
        raise InviteLinkDomainError(
            "Telegram could not create the invite link. Check bot permissions and try again."
        ) from exc

    invite_url = getattr(telegram_link, "invite_link", None)
    if not isinstance(invite_url, str) or not invite_url.startswith("https://t.me/"):
        logger.error(
            "Telegram returned an invalid invite-link response for campaign %s",
            campaign_id,
        )
        if isinstance(invite_url, str) and invite_url:
            try:
                revoked_response = await bot.revoke_chat_invite_link(
                    chat_id=target_chat_id,
                    invite_link=invite_url,
                )
                if not getattr(revoked_response, "is_revoked", False):
                    raise InviteLinkDomainError(
                        "Telegram returned an invalid link and revocation was not confirmed."
                    )
            except (TelegramAPIError, InviteLinkDomainError) as exc:
                logger.exception("Could not revoke an invalid invite-link response")
                raise InviteLinkDomainError(
                    "Telegram returned an invalid link; check the target chat's invite links."
                ) from exc
        raise InviteLinkDomainError(
            "Telegram returned an invalid invite-link response. "
            "Check the target chat's invite links."
        )

    actual_join_request_mode = getattr(
        telegram_link,
        "creates_join_request",
        creates_join_request,
    )
    if actual_join_request_mode is not creates_join_request:
        try:
            revoked_response = await bot.revoke_chat_invite_link(
                chat_id=target_chat_id,
                invite_link=invite_url,
            )
            if not getattr(revoked_response, "is_revoked", False):
                raise InviteLinkDomainError(
                    "Telegram did not confirm revocation of the unexpected invite link."
                )
        except (TelegramAPIError, InviteLinkDomainError) as exc:
            logger.exception(
                "Could not revoke an invite link after Telegram returned "
                "unexpected join-request mode"
            )
            raise InviteLinkDomainError(
                "Telegram returned an unexpected invite-link mode and revocation "
                "could not be confirmed."
            ) from exc
        raise InviteLinkDomainError(
            "Telegram returned an invite link with an unexpected join-request mode."
        )

    remote_expiry = getattr(telegram_link, "expire_date", None)
    if isinstance(remote_expiry, datetime):
        actual_expiry = (
            remote_expiry
            if remote_expiry.tzinfo is not None
            else remote_expiry.replace(tzinfo=UTC)
        )
    elif isinstance(remote_expiry, int) and not isinstance(remote_expiry, bool):
        actual_expiry = datetime.fromtimestamp(remote_expiry, UTC)
    else:
        actual_expiry = requested_expiry

    try:
        async with session_factory() as session:
            async with session.begin():
                current_campaign = await session.get(Campaign, campaign_id)
                if (
                    current_campaign is None
                    or current_campaign.status != "active"
                    or current_campaign.target_chat_id != target_chat_id
                ):
                    raise InviteLinkDomainError(
                        "Campaign state or destination changed while Telegram created the link."
                    )

                invite_link = InviteLink(
                    campaign_id=campaign_id,
                    invite_url=invite_url,
                    name=normalized_name,
                    creates_join_request=creates_join_request,
                    expire_at=actual_expiry,
                    created_by_telegram_id=actor_telegram_id,
                )
                session.add(invite_link)
                await session.flush()
                session.add(
                    AuditLog(
                        actor_telegram_id=actor_telegram_id,
                        action="campaign.invite_link.created",
                        object_type="invite_link",
                        object_id=str(invite_link.id),
                    )
                )
                await session.flush()
        return invite_link
    except Exception as exc:
        try:
            compensation = await bot.revoke_chat_invite_link(
                chat_id=target_chat_id,
                invite_link=invite_url,
            )
            if not getattr(compensation, "is_revoked", False):
                raise InviteLinkDomainError(
                    "Telegram did not confirm compensation revocation."
                )
        except (TelegramAPIError, InviteLinkDomainError):
            logger.exception(
                "Failed to compensate for an invite link that could not be persisted"
            )
            raise InviteLinkDomainError(
                "Invite link could not be saved and Telegram revocation could not be confirmed. "
                "Review the target chat's invite links before retrying."
            ) from exc
        if isinstance(exc, InviteLinkDomainError):
            raise
        if isinstance(exc, SQLAlchemyError):
            raise InviteLinkDomainError(
                "Invite link was revoked because its record could not be saved."
            ) from exc
        logger.exception("Unexpected error while persisting a campaign invite link")
        raise InviteLinkDomainError(
            "Invite link was revoked because its record could not be saved."
        ) from exc


async def list_campaign_invite_links(
    session: AsyncSession,
    *,
    campaign_id: int,
    limit: int = INVITE_LINK_PAGE_SIZE,
    offset: int = 0,
) -> list[InviteLink]:
    _validate_positive_id(campaign_id, "Campaign ID")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise InviteLinkDomainError("Limit must be an integer between 1 and 100.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise InviteLinkDomainError("Offset must be a non-negative integer.")

    result = await session.scalars(
        select(InviteLink)
        .where(InviteLink.campaign_id == campaign_id)
        .order_by(InviteLink.created_at.desc(), InviteLink.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.all())


async def revoke_campaign_invite_link(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    invite_link_id: int,
    actor_telegram_id: int,
) -> InviteLinkSummary:
    """Revoke one link created by this bot and persist the revocation audit."""
    _validate_positive_id(invite_link_id, "Invite link ID")
    _validate_positive_id(actor_telegram_id, "Telegram administrator ID")

    async with session_factory() as session:
        invite_link = await session.get(InviteLink, invite_link_id)
        if invite_link is None:
            raise InviteLinkDomainError("Invite link not found.")
        campaign = await session.get(Campaign, invite_link.campaign_id)
        if campaign is None:
            raise InviteLinkDomainError("The campaign for this invite link no longer exists.")
        if invite_link_status(invite_link) == "revoked":
            return InviteLinkSummary(
                id=invite_link.id,
                campaign_id=invite_link.campaign_id,
                name=invite_link.name,
                invite_url=invite_link.invite_url,
                status="revoked",
                creates_join_request=invite_link.creates_join_request,
                expire_at=invite_link.expire_at,
                revoked_at=invite_link.revoked_at,
            )
        if invite_link_status(invite_link) == "expired":
            return InviteLinkSummary(
                id=invite_link.id,
                campaign_id=invite_link.campaign_id,
                name=invite_link.name,
                invite_url=invite_link.invite_url,
                status="expired",
                creates_join_request=invite_link.creates_join_request,
                expire_at=invite_link.expire_at,
                revoked_at=invite_link.revoked_at,
            )
        target_chat_id = campaign.target_chat_id
        invite_url = invite_link.invite_url

    try:
        proof = await verify_campaign_destination(
            bot,
            target_chat_id=target_chat_id,
            actor_telegram_id=actor_telegram_id,
        )
    except CampaignDomainError as exc:
        raise InviteLinkDomainError(str(exc)) from exc

    if proof.target_chat_id != target_chat_id or proof.actor_telegram_id != actor_telegram_id:
        raise InviteLinkDomainError("Telegram permission proof does not match the invite link.")

    try:
        revoked_link = await bot.revoke_chat_invite_link(
            chat_id=target_chat_id,
            invite_link=invite_url,
        )
    except TelegramAPIError as exc:
        raise InviteLinkDomainError(
            "Telegram could not revoke the invite link. The local status was not changed."
        ) from exc

    if not getattr(revoked_link, "is_revoked", False):
        raise InviteLinkDomainError(
            "Telegram did not confirm invite-link revocation. The local status was not changed."
        )

    revoked_at = datetime.now(UTC)
    async with session_factory() as session:
        async with session.begin():
            current_link = await session.get(InviteLink, invite_link_id)
            if current_link is None:
                raise InviteLinkDomainError("Invite link record disappeared during revocation.")
            if current_link.revoked_at is None:
                current_link.revoked_at = revoked_at
                session.add(
                    AuditLog(
                        actor_telegram_id=actor_telegram_id,
                        action="campaign.invite_link.revoked",
                        object_type="invite_link",
                        object_id=str(current_link.id),
                    )
                )
            summary = InviteLinkSummary(
                id=current_link.id,
                campaign_id=current_link.campaign_id,
                name=current_link.name,
                invite_url=current_link.invite_url,
                status="revoked",
                creates_join_request=current_link.creates_join_request,
                expire_at=current_link.expire_at,
                revoked_at=current_link.revoked_at or revoked_at,
            )
    return summary


async def revoke_open_campaign_invite_links(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    campaign_id: int,
    actor_telegram_id: int,
) -> int:
    """Revoke all currently usable links before a campaign is paused or archived."""
    _validate_positive_id(campaign_id, "Campaign ID")
    now = datetime.now(UTC)
    async with session_factory() as session:
        links = list(
            (
                await session.scalars(
                    select(InviteLink)
                    .where(
                        InviteLink.campaign_id == campaign_id,
                        InviteLink.revoked_at.is_(None),
                    )
                    .order_by(InviteLink.id.asc())
                )
            ).all()
        )
        campaign = await session.get(Campaign, campaign_id)
        if campaign is None:
            raise InviteLinkDomainError("Campaign not found.")
        active_links = [
            link.id
            for link in links
            if invite_link_status(link, now=now) == "active"
        ]

    revoked_count = 0
    for link_id in active_links:
        summary = await revoke_campaign_invite_link(
            bot,
            session_factory,
            invite_link_id=link_id,
            actor_telegram_id=actor_telegram_id,
        )
        if summary.status == "revoked":
            revoked_count += 1
        elif summary.status == "expired":
            continue

    return revoked_count
