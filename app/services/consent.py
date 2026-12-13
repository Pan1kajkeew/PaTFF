"""Purpose-specific consent event ledger operations."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConsentEvent

CONSENT_NOTICE_VERSIONS = {
    "campaign_updates": "1.0",
    "interest_segmentation": "1.0",
}
CONSENT_PURPOSE_LABELS = {
    "campaign_updates": "Campaign updates",
    "interest_segmentation": "Interest-based segmentation",
}
CONSENT_NOTICE_TEXT = {
    "campaign_updates": (
        "I agree to receive campaign-related messages sent by the Telegram Audience "
        "Manager operator. This consent does not authorize messages from unrelated "
        "communities or third parties. I can withdraw this consent at any time."
    ),
    "interest_segmentation": (
        "I agree that interests I explicitly provide may be used to place me in "
        "relevant topic segments. The system will not infer sensitive traits or "
        "build hidden personal profiles. I can withdraw this consent at any time."
    ),
}
CONSENT_EVENT_GRANTED = "granted"
CONSENT_EVENT_REVOKED = "revoked"


class ConsentDomainError(ValueError):
    """Raised when a consent operation violates the domain contract."""


def _validate_user_id(telegram_user_id: int) -> None:
    if (
        isinstance(telegram_user_id, bool)
        or not isinstance(telegram_user_id, int)
        or telegram_user_id <= 0
    ):
        raise ConsentDomainError("A positive numeric Telegram user ID is required.")


def _validate_purpose(purpose: str) -> str:
    if not isinstance(purpose, str):
        raise ConsentDomainError("A supported consent purpose is required.")
    normalized = purpose.strip().lower()
    if normalized not in CONSENT_NOTICE_VERSIONS:
        raise ConsentDomainError("Unsupported consent purpose.")
    return normalized


async def get_current_consent_event(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    purpose: str,
) -> ConsentEvent | None:
    """Return the last appended event for one user and purpose."""
    _validate_user_id(telegram_user_id)
    normalized_purpose = _validate_purpose(purpose)
    return await session.scalar(
        select(ConsentEvent)
        .where(
            ConsentEvent.telegram_user_id == telegram_user_id,
            ConsentEvent.purpose == normalized_purpose,
        )
        .order_by(ConsentEvent.id.desc())
        .limit(1)
    )


async def has_active_consent(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    purpose: str,
) -> bool:
    """Consent is active only when the latest ledger event is granted."""
    current = await get_current_consent_event(
        session,
        telegram_user_id=telegram_user_id,
        purpose=purpose,
    )
    return current is not None and current.event_type == CONSENT_EVENT_GRANTED


async def grant_consent(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    purpose: str,
    notice_version: str,
) -> ConsentEvent:
    """Append explicit, versioned consent; caller owns the transaction.

    This operation must only be invoked after a direct user action on the
    purpose-specific consent notice, never as a side effect of /start.
    """
    _validate_user_id(telegram_user_id)
    normalized_purpose = _validate_purpose(purpose)
    current_notice_version = CONSENT_NOTICE_VERSIONS[normalized_purpose]
    if not isinstance(notice_version, str) or notice_version != current_notice_version:
        raise ConsentDomainError("The consent notice version is missing or outdated.")

    current = await get_current_consent_event(
        session,
        telegram_user_id=telegram_user_id,
        purpose=normalized_purpose,
    )
    if (
        current is not None
        and current.event_type == CONSENT_EVENT_GRANTED
        and current.notice_version == current_notice_version
    ):
        return current

    event = ConsentEvent(
        telegram_user_id=telegram_user_id,
        purpose=normalized_purpose,
        event_type=CONSENT_EVENT_GRANTED,
        notice_version=current_notice_version,
        source="telegram_bot",
        occurred_at=datetime.now(UTC),
    )
    session.add(event)
    await session.flush()
    return event


async def revoke_consent(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    purpose: str,
) -> ConsentEvent | None:
    """Append a revocation when consent is active; never mutate prior events."""
    _validate_user_id(telegram_user_id)
    normalized_purpose = _validate_purpose(purpose)
    current = await get_current_consent_event(
        session,
        telegram_user_id=telegram_user_id,
        purpose=normalized_purpose,
    )
    if current is None or current.event_type != CONSENT_EVENT_GRANTED:
        return None

    event = ConsentEvent(
        telegram_user_id=telegram_user_id,
        purpose=normalized_purpose,
        event_type=CONSENT_EVENT_REVOKED,
        notice_version=current.notice_version,
        source="telegram_bot",
        occurred_at=datetime.now(UTC),
    )
    session.add(event)
    await session.flush()
    return event
