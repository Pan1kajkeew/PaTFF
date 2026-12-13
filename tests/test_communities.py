"""Domain and persistence tests for the public community catalog."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db import build_engine, initialize_database
from app.services.communities import (
    CommunityCatalogError,
    DuplicateCommunityURL,
    create_community,
    list_communities,
    normalize_public_community_url,
    set_community_verification,
)


@pytest.fixture
async def db_session(tmp_path):
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'communities.db'}"
    engine = build_engine(database_url)
    await initialize_database(engine)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("@MyChannel", "https://t.me/mychannel"),
        ("t.me/MyChannel", "https://t.me/mychannel"),
        ("http://telegram.me/MyChannel/", "https://t.me/mychannel"),
        ("https://t.me/s/MyChannel", "https://t.me/mychannel"),
    ],
)
def test_normalize_public_community_url(value, expected) -> None:
    assert normalize_public_community_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        None,
        123,
        "https://example.com/mychannel",
        "https://t.me/+PrivateInviteHash",
        "https://t.me/joinchat/PrivateInviteHash",
        "https://t.me/c/123456789",
        "https://t.me/mychannel?start=tracking",
        "https://t.me/mychannel#post",
        "https://t.me:443/mychannel",
        "https://user@t.me/mychannel",
        "https://t.me//mychannel",
        "https://t.me/mychannel//",
        "ftp://t.me/mychannel",
    ],
)
def test_normalize_public_community_url_rejects_non_public_or_malformed_links(value) -> None:
    with pytest.raises(CommunityCatalogError):
        normalize_public_community_url(value)


@pytest.mark.asyncio
async def test_create_community_stores_canonical_pending_record(db_session) -> None:
    community = await create_community(
        db_session,
        title="  Public Education Channel  ",
        public_url="@EduChannel",
        community_type=" CHANNEL ",
        source=" manual ",
        source_reference="https://directory.example/telegram/edu",
        language=" ru ",
        category=" education ",
        description="  Publicly listed education resources.  ",
    )

    assert community.title == "Public Education Channel"
    assert community.public_url == "https://t.me/educhannel"
    assert community.community_type == "channel"
    assert community.source == "manual"
    assert community.source_reference == "https://directory.example/telegram/edu"
    assert community.language == "ru"
    assert community.category == "education"
    assert community.description == "Publicly listed education resources."
    assert community.verification_status == "pending"
    assert community.updated_at is not None


@pytest.mark.asyncio
async def test_create_community_rejects_duplicate_canonical_url(db_session) -> None:
    await create_community(
        db_session,
        title="Community A",
        public_url="https://t.me/MyChannel",
        community_type="channel",
    )

    with pytest.raises(DuplicateCommunityURL):
        await create_community(
            db_session,
            title="Community A duplicate",
            public_url="@mychannel",
            community_type="channel",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"title": "   "}, "Title"),
        ({"title": "x" * 256}, "Title"),
        ({"community_type": "private"}, "type"),
        ({"community_type": None}, "type"),
        ({"source": " "}, "Source"),
        ({"source_reference": 123}, "Source reference"),
        ({"language": 123}, "Language"),
        ({"category": 123}, "Category"),
        ({"description": 123}, "Description"),
    ],
)
async def test_create_community_rejects_invalid_domain_values(
    db_session, overrides, error
) -> None:
    values = {
        "title": "Valid title",
        "public_url": "https://t.me/validchannel",
        "community_type": "channel",
    }
    values.update(overrides)

    with pytest.raises(CommunityCatalogError, match=error):
        await create_community(db_session, **values)


@pytest.mark.asyncio
async def test_list_communities_filters_and_paginates_deterministically(db_session) -> None:
    first = await create_community(
        db_session,
        title="First",
        public_url="@firstchannel",
        community_type="channel",
        category="education",
        language="ru",
    )
    await create_community(
        db_session,
        title="Second",
        public_url="@secondgroup",
        community_type="group",
        category="gaming",
        language="en",
    )
    third = await create_community(
        db_session,
        title="Third",
        public_url="@thirdchannel",
        community_type="channel",
        category="education",
        language="ru",
    )
    await set_community_verification(
        db_session,
        first,
        status="verified",
        evidence_url="https://directory.example/first",
    )

    page_one = await list_communities(db_session, limit=1, offset=0)
    page_two = await list_communities(db_session, limit=1, offset=1)
    filtered = await list_communities(
        db_session,
        community_type=" CHANNEL ",
        verification_status="verified",
        category="education",
        language="ru",
    )

    assert [item.id for item in page_one] == [third.id]
    assert page_two[0].title == "Second"
    assert [item.id for item in filtered] == [first.id]


@pytest.mark.asyncio
async def test_list_communities_rejects_invalid_pagination_and_filters(db_session) -> None:
    invalid_calls = [
        {"limit": 0},
        {"limit": 101},
        {"limit": "10"},
        {"limit": True},
        {"offset": -1},
        {"offset": "0"},
        {"offset": True},
        {"community_type": 1},
        {"verification_status": None, "category": 1},
        {"language": 1},
    ]

    for parameters in invalid_calls:
        with pytest.raises(CommunityCatalogError):
            await list_communities(db_session, **parameters)


@pytest.mark.asyncio
async def test_community_verification_requires_evidence_and_valid_transitions(db_session) -> None:
    community = await create_community(
        db_session,
        title="Verification target",
        public_url="@verifychannel",
        community_type="channel",
    )

    with pytest.raises(CommunityCatalogError, match="evidence URL"):
        await set_community_verification(db_session, community, status="verified")

    await set_community_verification(
        db_session,
        community,
        status="verified",
        evidence_url="https://directory.example/verified",
    )
    verified_at = community.last_verified_at
    assert community.verification_status == "verified"
    assert verified_at is not None
    assert community.verification_evidence_url == "https://directory.example/verified"

    with pytest.raises(CommunityCatalogError, match="not allowed"):
        await set_community_verification(
            db_session,
            community,
            status="rejected",
            evidence_url="https://directory.example/rejected",
        )

    await set_community_verification(db_session, community, status="pending")
    assert community.verification_status == "pending"
    assert community.verification_evidence_url is None
    assert community.last_verified_at is None

    await set_community_verification(
        db_session,
        community,
        status="rejected",
        evidence_url="https://directory.example/rejected",
    )
    assert community.verification_status == "rejected"
    assert community.verification_evidence_url == "https://directory.example/rejected"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "evidence_url",
    [
        None,
        "ftp://directory.example/evidence",
        "http://localhost/private",
        "http://127.0.0.1/evidence",
        "http://192.168.1.10/evidence",
        "https://directory.example:8443/evidence",
        123,
    ],
)
async def test_verification_rejects_non_public_evidence_url(db_session, evidence_url) -> None:
    community = await create_community(
        db_session,
        title="Evidence target",
        public_url="@evidencechannel",
        community_type="channel",
    )

    with pytest.raises(CommunityCatalogError):
        await set_community_verification(
            db_session,
            community,
            status="verified",
            evidence_url=evidence_url,
        )
