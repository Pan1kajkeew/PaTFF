"""Tests for safe allowlisted public RSS/Atom discovery."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.models import AuditLog, Community
from app.services.discovery import (
    DiscoveryDomainError,
    PublicOnlyResolver,
    add_discovery_source,
    list_discovery_sources,
    parse_public_telegram_feed,
    scan_discovery_source,
    set_discovery_source_enabled,
)

ALLOWED = frozenset({"directory.example"})


@pytest.fixture
async def engine(tmp_path):
    db = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'discovery.db'}")
    await initialize_database(db)
    try:
        yield db
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_source_registration_requires_exact_allowlisted_https_host(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        with pytest.raises(DiscoveryDomainError, match="not approved"):
            async with session.begin():
                await add_discovery_source(
                    session,
                    label="Unapproved",
                    feed_url="https://evil.example/feed.xml",
                    allowed_hosts=ALLOWED,
                )
        with pytest.raises(DiscoveryDomainError, match="HTTPS"):
            async with session.begin():
                await add_discovery_source(
                    session,
                    label="HTTP",
                    feed_url="http://directory.example/feed.xml",
                    allowed_hosts=ALLOWED,
                )
        async with session.begin():
            source = await add_discovery_source(
                session,
                label="Approved directory",
                feed_url="https://directory.example/feed.xml",
                allowed_hosts=ALLOWED,
            )
        assert source.host == "directory.example"
        with pytest.raises(DiscoveryDomainError, match="already registered"):
            async with session.begin():
                await add_discovery_source(
                    session,
                    label="Duplicate",
                    feed_url="https://directory.example/feed.xml",
                    allowed_hosts=ALLOWED,
                )


def test_rss_parser_keeps_only_public_telegram_links_and_deduplicates():
    payload = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel>
      <item><title>Tech News</title><link>https://t.me/TechNews</link>
        <description>Public tech channel</description><category>technology</category>
        <language>en</language></item>
      <item><title>Private</title><link>https://t.me/+privateHash</link></item>
      <item><title>Duplicate</title><link>https://telegram.me/technews/</link></item>
      <item><title>External</title><link>https://example.com/group</link></item>
    </channel></rss>"""
    records = parse_public_telegram_feed(payload)
    assert len(records) == 1
    assert records[0].title == "Tech News"
    assert records[0].public_url == "https://t.me/technews"
    assert records[0].community_type == "channel"
    assert records[0].category == "technology"


def test_atom_parser_supports_link_href_and_rejects_dtd():
    payload = b"""<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>Open Source</title>
        <link rel="alternate" href="https://t.me/opensourcehub"/>
        <summary>Public community</summary>
      </entry>
    </feed>"""
    records = parse_public_telegram_feed(payload)
    assert len(records) == 1
    assert records[0].title == "Open Source"
    assert records[0].description == "Public community"
    with pytest.raises(DiscoveryDomainError, match="DTD"):
        parse_public_telegram_feed(
            b'<!DOCTYPE feed [<!ENTITY x "boom">]><feed><entry/></feed>'
        )


@pytest.mark.asyncio
async def test_scan_imports_pending_catalog_entries_and_audits(monkeypatch, engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            source = await add_discovery_source(
                session,
                label="Test directory",
                feed_url="https://directory.example/feed.xml",
                allowed_hosts=ALLOWED,
            )
        source_id = source.id

    monkeypatch.setattr(
        "app.services.discovery.fetch_public_feed",
        AsyncMock(
            return_value=b"""<rss><channel>
              <item><title>Community One</title><link>https://t.me/communityone</link></item>
              <item><title>Community Two</title><link>https://t.me/communitytwo</link></item>
              <item><title>Invalid</title><link>https://t.me/+private</link></item>
            </channel></rss>"""
        ),
    )
    result = await scan_discovery_source(factory, source_id=source_id, allowed_hosts=ALLOWED)
    assert result.discovered == 2
    assert result.imported == 2
    assert result.duplicates == 0
    assert result.rejected == 0

    async with factory() as session:
        communities = list((await session.scalars(select(Community))).all())
        audits = list((await session.scalars(select(AuditLog))).all())
        sources = await list_discovery_sources(session)
    assert {item.public_url for item in communities} == {
        "https://t.me/communityone",
        "https://t.me/communitytwo",
    }
    assert all(item.verification_status == "pending" for item in communities)
    assert all(item.source == f"feed:{source_id}" for item in communities)
    assert len(audits) == 1
    assert sources[0].last_imported_count == 2
    assert sources[0].last_checked_at is not None


@pytest.mark.asyncio
async def test_scan_rechecks_allowlist_before_fetch(monkeypatch, engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            source = await add_discovery_source(
                session,
                label="Directory",
                feed_url="https://directory.example/feed.xml",
                allowed_hosts=ALLOWED,
            )
        source_id = source.id
    fetch = AsyncMock()
    monkeypatch.setattr("app.services.discovery.fetch_public_feed", fetch)
    with pytest.raises(DiscoveryDomainError, match="not approved"):
        await scan_discovery_source(factory, source_id=source_id, allowed_hosts=frozenset())
    fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_disabled_source_cannot_be_scanned(monkeypatch, engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            source = await add_discovery_source(
                session,
                label="Disabled directory",
                feed_url="https://directory.example/feed.xml",
                allowed_hosts=ALLOWED,
            )
            source_id = source.id
            await set_discovery_source_enabled(
                session, source_id=source_id, enabled=False
            )
    fetch = AsyncMock()
    monkeypatch.setattr("app.services.discovery.fetch_public_feed", fetch)
    with pytest.raises(DiscoveryDomainError, match="disabled"):
        await scan_discovery_source(factory, source_id=source_id, allowed_hosts=ALLOWED)
    fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_public_dns_resolver_rejects_private_addresses(monkeypatch):
    import socket

    class FakeLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("127.0.0.1", 443),
                )
            ]

    monkeypatch.setattr(
        "app.services.discovery.asyncio.get_running_loop", lambda: FakeLoop()
    )
    with pytest.raises(DiscoveryDomainError, match="non-public"):
        await PublicOnlyResolver().resolve("directory.example", 443)


@pytest.mark.asyncio
async def test_public_dns_resolver_returns_pinned_public_addresses(monkeypatch):
    import socket

    class FakeLoop:
        async def getaddrinfo(self, *_args, **_kwargs):
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("93.184.216.34", 443),
                )
            ]

    monkeypatch.setattr(
        "app.services.discovery.asyncio.get_running_loop", lambda: FakeLoop()
    )
    records = await PublicOnlyResolver().resolve("directory.example", 443)
    assert records[0]["host"] == "93.184.216.34"
    assert records[0]["hostname"] == "directory.example"
