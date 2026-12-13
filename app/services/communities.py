"""Domain services for the privacy-first public community catalog."""

import ipaddress
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Community

ALLOWED_COMMUNITY_TYPES = frozenset({"channel", "group", "supergroup"})
VERIFICATION_STATUSES = frozenset({"pending", "verified", "rejected"})
ALLOWED_TELEGRAM_HOSTS = frozenset({"t.me", "telegram.me"})
USERNAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
LOCAL_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan")


class CommunityCatalogError(ValueError):
    """Raised when community catalog input violates domain rules."""


class DuplicateCommunityURL(CommunityCatalogError):
    """Raised when a canonical public community URL already exists."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def normalize_public_community_url(value: str) -> str:
    """Return a canonical public t.me URL; reject private invite links and other hosts."""
    if not isinstance(value, str) or not value.strip():
        raise CommunityCatalogError("A public Telegram community URL is required.")

    candidate = value.strip()
    if candidate.startswith("@"):
        candidate = f"https://t.me/{candidate[1:]}"
    elif "://" not in candidate:
        candidate = f"https://{candidate}"

    try:
        parsed = urlsplit(candidate)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise CommunityCatalogError("The community URL is malformed.") from exc

    if parsed.scheme.lower() not in {"http", "https"} or host not in ALLOWED_TELEGRAM_HOSTS:
        raise CommunityCatalogError("Only public t.me or telegram.me community links are allowed.")
    if parsed.username is not None or parsed.password is not None or port is not None:
        raise CommunityCatalogError(
            "Credentials and custom ports are not allowed in community URLs."
        )
    if parsed.query or parsed.fragment:
        raise CommunityCatalogError("Community URLs must not contain query strings or fragments.")

    raw_segments = parsed.path[1:].split("/") if parsed.path.startswith("/") else []
    if raw_segments and raw_segments[-1] == "":
        raw_segments.pop()
    if not raw_segments or any(not segment for segment in raw_segments):
        raise CommunityCatalogError("The URL must identify one public channel or group.")

    if len(raw_segments) == 2 and raw_segments[0].lower() == "s":
        username = raw_segments[1]
    elif len(raw_segments) == 1:
        username = raw_segments[0]
    else:
        raise CommunityCatalogError("The URL must identify one public channel or group.")

    if not USERNAME_PATTERN.fullmatch(username):
        raise CommunityCatalogError(
            "The URL must contain a valid public Telegram username, not a private invite link."
        )

    return f"https://t.me/{username.lower()}"


def _normalize_reference_url(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CommunityCatalogError(f"{field_name} must contain a valid public HTTP(S) URL.")

    candidate = value.strip()
    if not candidate or len(candidate) > 512:
        raise CommunityCatalogError(f"{field_name} must contain a valid public HTTP(S) URL.")
    try:
        parsed = urlsplit(candidate)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise CommunityCatalogError(
            f"{field_name} must contain a valid public HTTP(S) URL."
        ) from exc

    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.fragment
    ):
        raise CommunityCatalogError(f"{field_name} must contain a valid public HTTP(S) URL.")

    normalized_host = host.lower().rstrip(".")
    try:
        address = ipaddress.ip_address(normalized_host)
    except ValueError:
        if (
            normalized_host == "localhost"
            or normalized_host.endswith(LOCAL_HOST_SUFFIXES)
            or any(character.isspace() for character in normalized_host)
        ):
            raise CommunityCatalogError(
                f"{field_name} must contain a publicly reachable host."
            ) from None
    else:
        if not address.is_global:
            raise CommunityCatalogError(
                f"{field_name} must contain a publicly reachable host."
            )

    return candidate


def _optional_text(value: str | None, field_name: str, max_length: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CommunityCatalogError(f"{field_name} must be text.")
    normalized = value.strip()
    if not normalized:
        return None
    if len(normalized) > max_length:
        raise CommunityCatalogError(f"{field_name} must be {max_length} characters or fewer.")
    return normalized


async def create_community(
    session: AsyncSession,
    *,
    title: str,
    public_url: str,
    community_type: str,
    source: str = "manual",
    source_reference: str | None = None,
    language: str | None = None,
    category: str | None = None,
    description: str | None = None,
) -> Community:
    """Create a pending catalog record; transaction commit remains caller-owned."""
    normalized_title = title.strip() if isinstance(title, str) else ""
    if not normalized_title or len(normalized_title) > 255:
        raise CommunityCatalogError("Title must contain 1 to 255 characters.")

    normalized_type = community_type.strip().lower() if isinstance(community_type, str) else ""
    if normalized_type not in ALLOWED_COMMUNITY_TYPES:
        raise CommunityCatalogError("Community type must be channel, group or supergroup.")

    normalized_source = source.strip() if isinstance(source, str) else ""
    if not normalized_source or len(normalized_source) > 100:
        raise CommunityCatalogError("Source must contain 1 to 100 characters.")

    normalized_url = normalize_public_community_url(public_url)
    normalized_source_reference = _normalize_reference_url(
        source_reference, "Source reference"
    )
    normalized_language = _optional_text(language, "Language", 16)
    normalized_category = _optional_text(category, "Category", 100)
    normalized_description = _optional_text(description, "Description", 4000)

    existing = await session.scalar(
        select(Community.id).where(Community.public_url == normalized_url)
    )
    if existing is not None:
        raise DuplicateCommunityURL("A community with this public URL already exists.")

    community = Community(
        title=normalized_title,
        public_url=normalized_url,
        community_type=normalized_type,
        source=normalized_source,
        source_reference=normalized_source_reference,
        language=normalized_language,
        category=normalized_category,
        description=normalized_description,
        verification_status="pending",
    )
    try:
        async with session.begin_nested():
            session.add(community)
            await session.flush()
    except IntegrityError as exc:
        existing = await session.scalar(
            select(Community.id).where(Community.public_url == normalized_url)
        )
        if existing is not None:
            raise DuplicateCommunityURL(
                "A community with this public URL already exists."
            ) from exc
        raise

    return community


async def list_communities(
    session: AsyncSession,
    *,
    community_type: str | None = None,
    verification_status: str | None = None,
    category: str | None = None,
    language: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Community]:
    """Return a deterministic page of public catalog records."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise CommunityCatalogError("Limit must be an integer between 1 and 100.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise CommunityCatalogError("Offset must be a non-negative integer.")

    statement = select(Community)
    if community_type is not None:
        if not isinstance(community_type, str):
            raise CommunityCatalogError("Unsupported community type filter.")
        normalized_type = community_type.strip().lower()
        if normalized_type not in ALLOWED_COMMUNITY_TYPES:
            raise CommunityCatalogError("Unsupported community type filter.")
        statement = statement.where(Community.community_type == normalized_type)
    if verification_status is not None:
        if not isinstance(verification_status, str):
            raise CommunityCatalogError("Unsupported verification status filter.")
        normalized_status = verification_status.strip().lower()
        if normalized_status not in VERIFICATION_STATUSES:
            raise CommunityCatalogError("Unsupported verification status filter.")
        statement = statement.where(Community.verification_status == normalized_status)
    if category is not None:
        if not isinstance(category, str):
            raise CommunityCatalogError("Category filter must be text.")
        statement = statement.where(Community.category == category.strip())
    if language is not None:
        if not isinstance(language, str):
            raise CommunityCatalogError("Language filter must be text.")
        statement = statement.where(Community.language == language.strip())

    statement = (
        statement.order_by(Community.created_at.desc(), Community.id.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(statement)
    return list(result.all())


async def set_community_verification(
    session: AsyncSession,
    community: Community,
    *,
    status: str,
    evidence_url: str | None = None,
) -> Community:
    """Apply an explicit verification decision backed by a public evidence URL."""
    normalized_status = status.strip().lower() if isinstance(status, str) else ""
    if normalized_status not in VERIFICATION_STATUSES:
        raise CommunityCatalogError("Verification status must be pending, verified or rejected.")

    current_status = community.verification_status
    allowed_transitions = {
        "pending": {"verified", "rejected"},
        "verified": {"pending"},
        "rejected": {"pending"},
    }
    if normalized_status != current_status and normalized_status not in allowed_transitions.get(
        current_status, set()
    ):
        raise CommunityCatalogError(
            f"Verification transition from {current_status} to {normalized_status} is not allowed."
        )

    if normalized_status in {"verified", "rejected"}:
        normalized_evidence = _normalize_reference_url(evidence_url, "Verification evidence")
        if normalized_evidence is None:
            raise CommunityCatalogError(
                "A public evidence URL is required to verify or reject a community."
            )
        community.verification_evidence_url = normalized_evidence
    else:
        community.verification_evidence_url = None

    community.verification_status = normalized_status
    community.last_verified_at = utc_now() if normalized_status == "verified" else None
    community.updated_at = utc_now()
    await session.flush()
    return community
