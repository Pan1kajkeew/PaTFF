import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import Base, build_engine
from app.models import Community
from app.services.communities import (
    CommunityCatalogError,
    DuplicateCommunityURL,
    create_community,
    list_communities,
    normalize_public_community_url,
    set_community_verification,
)


@pytest.fixture
async def session(tmp_path):
    engine = build_engine(f"sqlite+aiosqlite:///{tmp_path / 'catalog.db'}")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as database_session:
            yield database_session
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://t.me/ExampleGroup/", "https://t.me/examplegroup"),
        ("telegram.me/s/ExampleChannel", "https://t.me/examplechannel"),
        ("@ExampleGroup", "https://t.me/examplegroup"),
        ("t.me/ExampleGroup", "https://t.me/examplegroup"),
    ],
)
def test_normalize_public_community_url(value: str, expected: str) -> None:
    assert normalize_public_community_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://t.me/+privateInviteHash",
        "https://t.me/joinchat/privateInviteHash",
        "https://t.me/c/123456/10",
        "https://example.com/publicgroup",
        "https://t.me/four",
        "https://t.me/examplegroup?start=tracking",
        "https://user:password@t.me/examplegroup",
    ],
)
def test_normalize_public_community_url_rejects_non_public_or_malformed_links(
    value: str,
) -> None:
    with pytest.raises(CommunityCatalogError):
        normalize_public_community_url(value)


@pytest.mark.asyncio
async def test_create_community_stores_public_metadata_as_pending(session) -> None:
    community = await create_community(
        session,
        title="  Example Community  ",
        public_url="https://telegram.me/ExampleCommunity",
        community_type="CHANNEL",
        source="official_directory",
        source_reference="https://directory.example/communities/example",
        language="ru",
        category="technology",
        description="Public description only.",
    )

    assert community.title == "Example Community"
    assert community.public_url == "https://t.me/examplecommunity"
    assert community.community_type == "channel"
    assert community.source_reference == "https://directory.example/communities/example"
    assert community.verification_status == "pending"
    assert community.verification_evidence_url is None
    assert community.last_verified_at is None
    assert community.updated_at is not None


@pytest.mark.asyncio
async def test_create_community_rejects_duplicate_canonical_url(session) -> None:
    await create_community(
        session,
        title="First",
        public_url="https://t.me/ExampleCommunity",
        community_type="group",
    )

    with pytest.raises(DuplicateCommunityURL):
        await create_community(
            session,
            title="Duplicate",
            public_url="https://telegram.me/examplecommunity/",
            community_type="group",
        )


@pytest.mark.asyncio
async def test_create_community_rejects_unsupported_type_and_bad_source_reference(
    session,
) -> None:
    with pytest.raises(CommunityCatalogError):
        await create_community(
            session,
            title="Invalid type",
            public_url="https://t.me/examplecommunity",
            community_type="bot",
        )

    with pytest.raises(CommunityCatalogError):
        await create_community(
            session,
            title="Invalid reference",
            public_url="https://t.me/othercommunity",
            community_type="channel",
            source_reference="file:///etc/passwd",
        )


@pytest.mark.asyncio
async def test_list_communities_filters_and_paginates_deterministically(session) -> None:
    first = await create_community(
        session,
        title="First",
        public_url="https://t.me/firstcommunity",
        community_type="channel",
        category="tech",
        language="ru",
    )
    second = await create_community(
        session,
        title="Second",
        public_url="https://t.me/secondcommunity",
        community_type="group",
        category="tech",
        language="en",
    )
    third = await create_community(
        session,
        title="Third",
        public_url="https://t.me/thirdcommunity",
        community_type="channel",
        category="news",
        language="ru",
    )
    await session.flush()

    await set_community_verification(
        session,
        first,
        status="verified",
        evidence_url="https://t.me/firstcommunity",
    )

    page = await list_communities(session, limit=2, offset=0)
    next_page = await list_communities(session, limit=2, offset=2)
    verified = await list_communities(session, verification_status="verified")
    tech_channels = await list_communities(
        session,
        community_type="channel",
        category="tech",
        language="ru",
    )

    assert [item.id for item in page] == [third.id, second.id]
    assert [item.id for item in next_page] == [first.id]
    assert [item.id for item in verified] == [first.id]
    assert [item.id for item in tech_channels] == [first.id]


@pytest.mark.asyncio
async def test_verification_requires_public_evidence_and_valid_transitions(session) -> None:
    community = await create_community(
        session,
        title="Evidence Community",
        public_url="https://t.me/evidencecommunity",
        community_type="channel",
    )

    with pytest.raises(CommunityCatalogError):
        await set_community_verification(session, community, status="verified")

    await set_community_verification(
        session,
        community,
        status="verified",
        evidence_url="https://t.me/evidencecommunity",
    )
    assert community.verification_status == "verified"
    assert community.verification_evidence_url == "https://t.me/evidencecommunity"
    assert community.last_verified_at is not None

    with pytest.raises(CommunityCatalogError):
        await set_community_verification(
            session,
            community,
            status="rejected",
            evidence_url="https://t.me/evidencecommunity",
        )

    await set_community_verification(session, community, status="pending")
    assert community.verification_status == "pending"
    assert community.verification_evidence_url is None
    assert community.last_verified_at is None

    await set_community_verification(
        session,
        community,
        status="rejected",
        evidence_url="https://t.me/evidencecommunity",
    )
    assert community.verification_status == "rejected"


@pytest.mark.asyncio
async def test_list_communities_rejects_invalid_pagination(session) -> None:
    with pytest.raises(CommunityCatalogError):
        await list_communities(session, limit=0)
    with pytest.raises(CommunityCatalogError):
        await list_communities(session, offset=-1)


@pytest.mark.asyncio
async def test_catalog_model_does_not_store_audience_member_lists(session) -> None:
    community = await create_community(
        session,
        title="Metadata Only",
        public_url="https://t.me/metadatacommunity",
        community_type="group",
    )
    assert isinstance(community, Community)
    assert not hasattr(community, "members")
    assert not hasattr(community, "member_ids")



@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_reference",
    [
        "http://localhost/source",
        "https://127.0.0.1/source",
        "https://192.168.1.10/source",
        "https://metadata.local/source",
        "https://service.internal/source",
    ],
)
async def test_create_community_rejects_non_public_provenance_hosts(
    session,
    source_reference: str,
) -> None:
    with pytest.raises(CommunityCatalogError):
        await create_community(
            session,
            title="Untrusted provenance",
            public_url="https://t.me/provenancecommunity",
            community_type="channel",
            source_reference=source_reference,
        )
