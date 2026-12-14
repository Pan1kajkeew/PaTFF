"""Allowlisted RSS/Atom discovery of public Telegram community links."""

import asyncio
import ipaddress
import socket
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import aiohttp
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AuditLog, DiscoverySource
from app.services.communities import (
    CommunityCatalogError,
    DuplicateCommunityURL,
    create_community,
    normalize_public_community_url,
)

MAX_FEED_BYTES = 1024 * 1024
MAX_FEED_ITEMS = 100
FEED_TIMEOUT_SECONDS = 10
ALLOWED_CONTENT_TYPES = frozenset(
    {"application/rss+xml", "application/atom+xml", "application/xml", "text/xml"}
)


class DiscoveryDomainError(ValueError):
    """Raised when a feed source or scan violates discovery safeguards."""


@dataclass(frozen=True)
class FeedCommunity:
    title: str
    public_url: str
    community_type: str
    description: str | None
    category: str | None
    language: str | None


@dataclass(frozen=True)
class FeedScanResult:
    discovered: int
    imported: int
    duplicates: int
    rejected: int


def normalize_feed_url(value: str, allowed_hosts: frozenset[str]) -> tuple[str, str]:
    if not isinstance(value, str) or not value.strip():
        raise DiscoveryDomainError("A public HTTPS RSS/Atom feed URL is required.")
    try:
        parsed = urlsplit(value.strip())
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise DiscoveryDomainError("The feed URL is malformed.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
    ):
        raise DiscoveryDomainError(
            "Feed URLs must use HTTPS without credentials, ports or fragments."
        )
    normalized_host = host.lower().rstrip(".")
    labels = normalized_host.split(".")
    if (
        len(normalized_host) > 253
        or any(
            not label
            or len(label) > 63
            or label.startswith("-")
            or label.endswith("-")
            or not all(char.isascii() and (char.isalnum() or char == "-") for char in label)
            for label in labels
        )
    ):
        raise DiscoveryDomainError("The feed hostname is invalid.")
    if normalized_host not in allowed_hosts:
        raise DiscoveryDomainError(
            "This feed host is not approved. Add its exact hostname to DISCOVERY_ALLOWED_HOSTS."
        )
    if len(value.strip()) > 512:
        raise DiscoveryDomainError("Feed URL must be 512 characters or fewer.")
    return value.strip(), normalized_host


async def add_discovery_source(
    session: AsyncSession,
    *,
    label: str,
    feed_url: str,
    allowed_hosts: frozenset[str],
) -> DiscoverySource:
    normalized_label = label.strip() if isinstance(label, str) else ""
    if not normalized_label or len(normalized_label) > 100:
        raise DiscoveryDomainError("Source label must contain 1 to 100 characters.")
    normalized_url, host = normalize_feed_url(feed_url, allowed_hosts)
    existing = await session.scalar(
        select(DiscoverySource.id).where(DiscoverySource.feed_url == normalized_url)
    )
    if existing is not None:
        raise DiscoveryDomainError("This feed URL is already registered.")
    source = DiscoverySource(label=normalized_label, feed_url=normalized_url, host=host)
    try:
        async with session.begin_nested():
            session.add(source)
            await session.flush()
    except IntegrityError as exc:
        raise DiscoveryDomainError("This feed URL is already registered.") from exc
    return source


async def list_discovery_sources(
    session: AsyncSession, *, limit: int = 50
) -> list[DiscoverySource]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise DiscoveryDomainError("Limit must be between 1 and 100.")
    rows = await session.scalars(
        select(DiscoverySource).order_by(DiscoverySource.id.asc()).limit(limit)
    )
    return list(rows.all())

async def set_discovery_source_enabled(
    session: AsyncSession, *, source_id: int, enabled: bool
) -> DiscoverySource:
    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id <= 0:
        raise DiscoveryDomainError("Source ID must be a positive integer.")
    if not isinstance(enabled, bool):
        raise DiscoveryDomainError("Source enabled state must be boolean.")
    source = await session.get(DiscoverySource, source_id)
    if source is None:
        raise DiscoveryDomainError("Discovery source not found.")
    source.enabled = enabled
    await session.flush()
    return source


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, *names: str) -> str | None:
    accepted = {name.lower() for name in names}
    for child in list(element):
        if _local_name(child.tag) in accepted:
            value = " ".join("".join(child.itertext()).split())
            if value:
                return value
    return None


def _entry_link(element: ET.Element) -> str | None:
    for child in list(element):
        if _local_name(child.tag) != "link":
            continue
        value = child.attrib.get("href") or child.text
        if value and child.attrib.get("rel") in {None, "", "alternate"}:
            return value.strip()
    return None


def parse_public_telegram_feed(payload: bytes) -> list[FeedCommunity]:
    if not payload or len(payload) > MAX_FEED_BYTES:
        raise DiscoveryDomainError("Feed is empty or exceeds the one MiB size limit.")
    upper = payload.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise DiscoveryDomainError("XML DTD and entity declarations are not allowed.")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise DiscoveryDomainError("Feed XML could not be parsed.") from exc
    if _local_name(root.tag) not in {"rss", "feed", "rdf"}:
        raise DiscoveryDomainError("Only RSS and Atom feeds are supported.")
    entries = [
        item for item in root.iter()
        if _local_name(item.tag) in {"item", "entry"}
    ][:MAX_FEED_ITEMS]
    communities: list[FeedCommunity] = []
    seen_urls: set[str] = set()
    for entry in entries:
        raw_link = _entry_link(entry)
        if not raw_link:
            continue
        try:
            public_url = normalize_public_community_url(raw_link)
        except CommunityCatalogError:
            continue
        if public_url in seen_urls:
            continue
        seen_urls.add(public_url)
        title = _child_text(entry, "title") or public_url.rsplit("/", 1)[-1]
        description = _child_text(entry, "description", "summary", "content")
        category = _child_text(entry, "category")
        language = _child_text(entry, "language")
        declared_type = _child_text(entry, "community_type", "type")
        community_type = (
            declared_type.lower()
            if declared_type and declared_type.lower() in {"channel", "group", "supergroup"}
            else "channel"
        )
        communities.append(
            FeedCommunity(
                title=title[:255],
                public_url=public_url,
                community_type=community_type,
                description=description[:4000] if description else None,
                category=category[:100] if category else None,
                language=language[:16] if language else None,
            )
        )
    return communities


class PublicOnlyResolver(aiohttp.abc.AbstractResolver):
    """Resolve feed hosts only to globally routable addresses, preventing SSRF."""

    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_UNSPEC
    ) -> list[dict[str, object]]:
        loop = asyncio.get_running_loop()
        try:
            records = await loop.getaddrinfo(
                host, port, family=family, type=socket.SOCK_STREAM
            )
        except OSError as exc:
            raise DiscoveryDomainError("Feed hostname could not be resolved.") from exc
        resolved: list[dict[str, object]] = []
        for address_family, _socktype, proto, _canonname, sockaddr in records:
            address = ipaddress.ip_address(sockaddr[0])
            if not address.is_global:
                raise DiscoveryDomainError(
                    "Feed hostname resolved to a non-public IP address."
                )
            resolved.append(
                {
                    "hostname": host,
                    "host": str(address),
                    "port": port,
                    "family": address_family,
                    "proto": proto,
                    "flags": 0,
                }
            )
        if not resolved:
            raise DiscoveryDomainError("Feed hostname returned no usable public addresses.")
        return resolved

    async def close(self) -> None:
        return None


async def fetch_public_feed(feed_url: str) -> bytes:
    timeout = aiohttp.ClientTimeout(total=FEED_TIMEOUT_SECONDS)
    connector = aiohttp.TCPConnector(
        resolver=PublicOnlyResolver(),
        use_dns_cache=False,
        ssl=True,
    )
    try:
        async with aiohttp.ClientSession(
            timeout=timeout,
            connector=connector,
            headers={"User-Agent": "PaTFF-PublicFeedAdapter/1.0"},
        ) as client:
            async with client.get(feed_url, allow_redirects=False) as response:
                if response.status != 200:
                    raise DiscoveryDomainError(
                        f"Feed server returned HTTP {response.status}; redirects are not followed."
                    )
                if response.content_type not in ALLOWED_CONTENT_TYPES:
                    raise DiscoveryDomainError(
                        "Feed server returned an unsupported content type."
                    )
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.content.iter_chunked(65536):
                    total += len(chunk)
                    if total > MAX_FEED_BYTES:
                        raise DiscoveryDomainError(
                            "Feed response exceeds the one MiB size limit."
                        )
                    chunks.append(chunk)
                return b"".join(chunks)
    except DiscoveryDomainError:
        raise
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise DiscoveryDomainError(
            "Feed request failed or exceeded the ten-second timeout."
        ) from exc


async def scan_discovery_source(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    source_id: int,
    allowed_hosts: frozenset[str],
) -> FeedScanResult:
    async with session_factory() as session:
        source = await session.get(DiscoverySource, source_id)
        if source is None:
            raise DiscoveryDomainError("Discovery source not found.")
        if not source.enabled:
            raise DiscoveryDomainError("Discovery source is disabled.")
        feed_url = source.feed_url
        normalized_url, host = normalize_feed_url(feed_url, allowed_hosts)
        if host != source.host:
            raise DiscoveryDomainError("Stored feed hostname does not match its validated URL.")

    try:
        payload = await fetch_public_feed(normalized_url)
        communities = parse_public_telegram_feed(payload)
    except DiscoveryDomainError as exc:
        async with session_factory() as session:
            async with session.begin():
                source = await session.get(DiscoverySource, source_id)
                if source is not None:
                    source.last_checked_at = datetime.now(UTC)
                    source.last_error = str(exc)[:500]
        raise

    imported = duplicates = rejected = 0
    async with session_factory() as session:
        async with session.begin():
            source = await session.get(DiscoverySource, source_id)
            if source is None or not source.enabled:
                raise DiscoveryDomainError(
                    "Discovery source was removed or disabled during scan."
                )
            for item in communities:
                try:
                    await create_community(
                        session,
                        title=item.title,
                        public_url=item.public_url,
                        community_type=item.community_type,
                        source=f"feed:{source.id}",
                        source_reference=source.feed_url,
                        category=item.category,
                        language=item.language,
                        description=item.description,
                    )
                    imported += 1
                except DuplicateCommunityURL:
                    duplicates += 1
                except CommunityCatalogError:
                    rejected += 1
            source.last_checked_at = datetime.now(UTC)
            source.last_error = None
            source.last_imported_count = imported
            session.add(
                AuditLog(
                    actor_telegram_id=None,
                    action="discovery.source.scanned",
                    object_type="discovery_source",
                    object_id=str(source.id),
                )
            )
    return FeedScanResult(
        discovered=len(communities),
        imported=imported,
        duplicates=duplicates,
        rejected=rejected,
    )
