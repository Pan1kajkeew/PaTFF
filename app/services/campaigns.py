"""Campaign lifecycle domain rules and target-chat permission verification."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Campaign

CAMPAIGN_STATUSES = frozenset(
    {"draft", "active", "pausing", "paused", "archiving", "archived"}
)
DESTINATION_PROOF_MAX_AGE = timedelta(minutes=5)
CAMPAIGN_TRANSITIONS = {
    "draft": frozenset({"active", "archiving"}),
    "active": frozenset({"pausing", "archiving"}),
    "pausing": frozenset({"paused", "archiving"}),
    "paused": frozenset({"active", "archiving"}),
    "archiving": frozenset({"archived"}),
    "archived": frozenset(),
}


class CampaignDomainError(ValueError):
    """Raised when a campaign operation violates domain or Telegram access rules."""


@dataclass(frozen=True, slots=True)
class CampaignDestinationProof:
    """Fresh proof that both the operator and bot can administer the target chat."""

    target_chat_id: int
    bot_telegram_id: int
    actor_telegram_id: int
    verified_at: datetime


def _validate_actor_id(actor_telegram_id: int) -> None:
    if (
        isinstance(actor_telegram_id, bool)
        or not isinstance(actor_telegram_id, int)
        or actor_telegram_id <= 0
    ):
        raise CampaignDomainError("A positive numeric Telegram administrator ID is required.")


def _require_chat_administrator(member: object, *, subject: str) -> None:
    status = getattr(member, "status", None)
    if status not in {"creator", "administrator"}:
        raise CampaignDomainError(
            f"The {subject} account is not an administrator of the target chat."
        )


async def verify_campaign_destination(
    bot: Bot,
    *,
    target_chat_id: int,
    actor_telegram_id: int,
) -> CampaignDestinationProof:
    """Verify actor and bot privileges at activation time using Telegram Bot API.

    The destination must be a group, supergroup or channel. The bot must be creator
    or an administrator with can_invite_users enabled. The human actor must be
    creator or administrator. No message or invite is sent.
    """
    if isinstance(target_chat_id, bool) or not isinstance(target_chat_id, int):
        raise CampaignDomainError("Target chat ID must be a numeric Telegram group/channel ID.")
    if target_chat_id >= 0:
        raise CampaignDomainError(
            "Target chat ID must be a negative group/channel ID, not a personal user ID."
        )
    _validate_actor_id(actor_telegram_id)

    bot_id = getattr(bot, "id", None)
    if isinstance(bot_id, bool) or not isinstance(bot_id, int) or bot_id <= 0:
        raise CampaignDomainError(
            "The bot identity is unavailable; target permissions cannot be checked."
        )

    try:
        chat = await bot.get_chat(chat_id=target_chat_id)
        actor_member = await bot.get_chat_member(
            chat_id=target_chat_id,
            user_id=actor_telegram_id,
        )
        bot_member = await bot.get_chat_member(
            chat_id=target_chat_id,
            user_id=bot_id,
        )
    except TelegramAPIError as exc:
        raise CampaignDomainError(
            "Telegram could not verify target-chat permissions. Check the chat ID and bot access."
        ) from exc

    if getattr(chat, "type", None) not in {"group", "supergroup", "channel"}:
        raise CampaignDomainError(
            "Campaign destination must be a Telegram group, supergroup or channel."
        )

    _require_chat_administrator(actor_member, subject="operator")
    _require_chat_administrator(bot_member, subject="bot")

    bot_status = getattr(bot_member, "status", None)
    if bot_status == "administrator" and not getattr(
        bot_member, "can_invite_users", False
    ):
        raise CampaignDomainError(
            "The bot must have the Telegram permission to invite users in the target chat."
        )

    return CampaignDestinationProof(
        target_chat_id=target_chat_id,
        bot_telegram_id=bot_id,
        actor_telegram_id=actor_telegram_id,
        verified_at=datetime.now(UTC),
    )


async def create_campaign(
    session: AsyncSession,
    *,
    name: str,
    target_chat_id: int,
) -> Campaign:
    """Create a draft for an operator-administered group/channel; no outreach occurs."""
    if not isinstance(name, str):
        raise CampaignDomainError("Campaign name must be text.")
    normalized_name = name.strip()
    if not normalized_name or len(normalized_name) > 160:
        raise CampaignDomainError("Campaign name must contain 1 to 160 characters.")
    if isinstance(target_chat_id, bool) or not isinstance(target_chat_id, int):
        raise CampaignDomainError("Target chat ID must be a numeric Telegram group/channel ID.")
    if target_chat_id >= 0:
        raise CampaignDomainError(
            "Target chat ID must be a negative group/channel ID, not a personal user ID."
        )

    campaign = Campaign(
        name=normalized_name,
        target_chat_id=target_chat_id,
        status="draft",
    )
    session.add(campaign)
    await session.flush()
    return campaign


async def get_campaign(
    session: AsyncSession,
    *,
    campaign_id: int,
) -> Campaign | None:
    if isinstance(campaign_id, bool) or not isinstance(campaign_id, int) or campaign_id <= 0:
        raise CampaignDomainError("Campaign ID must be a positive integer.")
    return await session.get(Campaign, campaign_id)


async def list_campaigns(
    session: AsyncSession,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Campaign]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise CampaignDomainError("Limit must be an integer between 1 and 100.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise CampaignDomainError("Offset must be a non-negative integer.")

    statement = select(Campaign)
    if status is not None:
        if not isinstance(status, str) or status.strip().lower() not in CAMPAIGN_STATUSES:
            raise CampaignDomainError("Unsupported campaign status filter.")
        statement = statement.where(Campaign.status == status.strip().lower())

    result = await session.scalars(
        statement.order_by(Campaign.created_at.desc(), Campaign.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.all())


async def transition_campaign(
    session: AsyncSession,
    campaign: Campaign,
    *,
    new_status: str,
    destination_proof: CampaignDestinationProof | None = None,
) -> Campaign:
    normalized_status = new_status.strip().lower() if isinstance(new_status, str) else ""
    if normalized_status not in CAMPAIGN_STATUSES:
        raise CampaignDomainError("Campaign status must be draft, active, paused or archived.")

    if normalized_status == campaign.status:
        return campaign

    allowed = CAMPAIGN_TRANSITIONS.get(campaign.status)
    if allowed is None or normalized_status not in allowed:
        raise CampaignDomainError(
            f"Campaign transition from {campaign.status} to {normalized_status} is not allowed."
        )

    if normalized_status == "active":
        if destination_proof is None:
            raise CampaignDomainError(
                "Activation requires fresh proof of operator and bot permissions "
                "in the target chat."
            )
        _validate_actor_id(destination_proof.actor_telegram_id)
        if (
            isinstance(destination_proof.target_chat_id, bool)
            or destination_proof.target_chat_id != campaign.target_chat_id
        ):
            raise CampaignDomainError(
                "Destination permission proof belongs to a different target chat."
            )
        if (
            isinstance(destination_proof.bot_telegram_id, bool)
            or not isinstance(destination_proof.bot_telegram_id, int)
            or destination_proof.bot_telegram_id <= 0
        ):
            raise CampaignDomainError(
                "Destination permission proof has an invalid bot identity."
            )
        if (
            not isinstance(destination_proof.verified_at, datetime)
            or destination_proof.verified_at.tzinfo is None
            or destination_proof.verified_at.utcoffset() is None
        ):
            raise CampaignDomainError(
                "Destination permission proof must have a timezone-aware timestamp."
            )
        proof_age = datetime.now(UTC) - destination_proof.verified_at.astimezone(UTC)
        if proof_age < timedelta(0) or proof_age > DESTINATION_PROOF_MAX_AGE:
            raise CampaignDomainError(
                "Destination permission proof is expired; repeat the Telegram permission check."
            )
        campaign.destination_verified_at = destination_proof.verified_at
        campaign.destination_verified_by_telegram_id = destination_proof.actor_telegram_id
    elif destination_proof is not None:
        raise CampaignDomainError(
            "Destination permission proof is only accepted during activation."
        )

    campaign.status = normalized_status
    campaign.updated_at = datetime.now(UTC)
    await session.flush()
    return campaign
