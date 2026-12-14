"""Consent-gated storage and privacy-preserving aggregation of user-declared interests."""

import re
import unicodedata

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConsentEvent, InterestProfile
from app.services.consent import has_active_consent

MAX_INTERESTS_PER_USER = 10
MAX_INTEREST_LENGTH = 64
DEFAULT_MIN_SEGMENT_SIZE = 5


class InterestDomainError(ValueError):
    """Raised when an interest operation violates consent or domain rules."""


def normalize_interest(value: str) -> tuple[str, str]:
    if not isinstance(value, str):
        raise InterestDomainError("Interest must be text.")
    display = " ".join(unicodedata.normalize("NFKC", value).split())
    normalized = display.casefold()
    if not display or len(display) > MAX_INTEREST_LENGTH:
        raise InterestDomainError("Interest must contain 1 to 64 characters.")
    if any(unicodedata.category(char).startswith("C") for char in display):
        raise InterestDomainError("Interest contains unsupported control characters.")
    if not re.search(r"[^\\W_]", display, flags=re.UNICODE):
        raise InterestDomainError("Interest must contain at least one letter or number.")
    return display, normalized


async def _require_interest_consent(
    session: AsyncSession, telegram_user_id: int
) -> None:
    if (
        isinstance(telegram_user_id, bool)
        or not isinstance(telegram_user_id, int)
        or telegram_user_id <= 0
    ):
        raise InterestDomainError("A positive Telegram user ID is required.")
    if not await has_active_consent(
        session,
        telegram_user_id=telegram_user_id,
        purpose="interest_segmentation",
    ):
        raise InterestDomainError(
            "Active interest-segmentation consent is required. "
            "Open /consent and review the notice."
        )


async def add_interest(
    session: AsyncSession, *, telegram_user_id: int, interest: str
) -> InterestProfile:
    await _require_interest_consent(session, telegram_user_id)
    display, normalized = normalize_interest(interest)
    existing = await session.scalar(
        select(InterestProfile).where(
            InterestProfile.telegram_user_id == telegram_user_id,
            InterestProfile.normalized_interest == normalized,
        )
    )
    if existing is not None:
        raise InterestDomainError("This interest is already in your list.")
    count = await session.scalar(
        select(func.count())
        .select_from(InterestProfile)
        .where(InterestProfile.telegram_user_id == telegram_user_id)
    )
    if count >= MAX_INTERESTS_PER_USER:
        raise InterestDomainError(
            f"You can store at most {MAX_INTERESTS_PER_USER} interests."
        )
    record = InterestProfile(
        telegram_user_id=telegram_user_id,
        interest=display,
        normalized_interest=normalized,
    )
    try:
        async with session.begin_nested():
            session.add(record)
            await session.flush()
    except IntegrityError as exc:
        raise InterestDomainError("This interest is already in your list.") from exc
    return record


async def list_user_interests(
    session: AsyncSession, *, telegram_user_id: int
) -> list[InterestProfile]:
    await _require_interest_consent(session, telegram_user_id)
    result = await session.scalars(
        select(InterestProfile)
        .where(InterestProfile.telegram_user_id == telegram_user_id)
        .order_by(InterestProfile.normalized_interest, InterestProfile.id)
    )
    return list(result.all())


async def remove_interest(
    session: AsyncSession, *, telegram_user_id: int, interest: str
) -> bool:
    await _require_interest_consent(session, telegram_user_id)
    _display, normalized = normalize_interest(interest)
    record = await session.scalar(
        select(InterestProfile).where(
            InterestProfile.telegram_user_id == telegram_user_id,
            InterestProfile.normalized_interest == normalized,
        )
    )
    if record is None:
        return False
    await session.delete(record)
    await session.flush()
    return True


async def delete_user_interests(
    session: AsyncSession, *, telegram_user_id: int
) -> int:
    """Erase declared interests when the user withdraws segmentation consent."""
    result = await session.execute(
        delete(InterestProfile).where(
            InterestProfile.telegram_user_id == telegram_user_id
        )
    )
    return int(result.rowcount or 0)


async def get_aggregate_interest_counts(
    session: AsyncSession,
    *,
    min_segment_size: int = DEFAULT_MIN_SEGMENT_SIZE,
    limit: int = 50,
) -> list[tuple[str, int]]:
    """Return only consented, thresholded aggregates; never expose user identifiers."""
    if (
        isinstance(min_segment_size, bool)
        or not isinstance(min_segment_size, int)
        or min_segment_size < DEFAULT_MIN_SEGMENT_SIZE
    ):
        raise InterestDomainError("The minimum segment size cannot be lower than five.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise InterestDomainError("Limit must be between 1 and 100.")

    latest_event_id = (
        select(func.max(ConsentEvent.id))
        .where(
            ConsentEvent.telegram_user_id == InterestProfile.telegram_user_id,
            ConsentEvent.purpose == "interest_segmentation",
        )
        .correlate(InterestProfile)
        .scalar_subquery()
    )
    count_expr = func.count(func.distinct(InterestProfile.telegram_user_id))
    statement = (
        select(InterestProfile.interest, count_expr)
        .join(ConsentEvent, ConsentEvent.id == latest_event_id)
        .where(ConsentEvent.event_type == "granted")
        .group_by(InterestProfile.normalized_interest, InterestProfile.interest)
        .having(count_expr >= min_segment_size)
        .order_by(count_expr.desc(), InterestProfile.normalized_interest.asc())
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()
    return [(str(topic), int(count)) for topic, count in rows]
