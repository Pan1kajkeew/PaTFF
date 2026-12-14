"""Persistence models. Only consent-based user records are represented here."""
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class Community(Base):
    __tablename__ = "communities"
    __table_args__ = (
        UniqueConstraint("public_url", name="uq_communities_public_url"),
        Index("ix_communities_verification_status", "verification_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    public_url: Mapped[str] = mapped_column(String(512), nullable=False)
    community_type: Mapped[str] = mapped_column(String(32), nullable=False)
    language: Mapped[str | None] = mapped_column(String(16))
    category: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(100), nullable=False, default="manual")
    source_reference: Mapped[str | None] = mapped_column(String(512))
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", server_default="pending"
    )
    verification_evidence_url: Mapped[str | None] = mapped_column(String(512))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(
            "target_chat_id < 0",
            name="ck_campaigns_negative_target_chat",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'pausing', 'paused', 'archiving', 'archived')",
            name="ck_campaigns_status",
        ),
        CheckConstraint(
            "status != 'active' OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND destination_verified_by_telegram_id > 0)",
            name="ck_campaigns_active_requires_destination_proof",
        ),
        CheckConstraint(
            "(destination_verified_at IS NULL AND destination_verified_by_telegram_id IS NULL) "
            "OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND destination_verified_by_telegram_id > 0)",
            name="ck_campaigns_destination_proof_pair",
        ),
        Index("ix_campaigns_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    target_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default="draft"
    )
    destination_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    destination_verified_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class InviteLink(Base):
    __tablename__ = "invite_links"
    __table_args__ = (
        CheckConstraint(
            "created_by_telegram_id IS NULL OR created_by_telegram_id > 0",
            name="ck_invite_links_positive_creator",
        ),
        CheckConstraint(
            "length(name) BETWEEN 1 AND 32",
            name="ck_invite_links_name_length",
        ),
        Index(
            "ix_invite_links_campaign_created_at",
            "campaign_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), nullable=False)
    invite_url: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    creates_join_request: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ConsentRecord(Base):
    __tablename__ = "consent_records"
    __table_args__ = (
        UniqueConstraint("telegram_user_id", "purpose", name="uq_consent_user_purpose"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(120), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(40), nullable=False)
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConsentEvent(Base):
    """Append-only record of one user's purpose-specific consent action."""

    __tablename__ = "consent_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('granted', 'revoked')",
            name="ck_consent_events_event_type",
        ),
        CheckConstraint(
            "telegram_user_id > 0",
            name="ck_consent_events_positive_user_id",
        ),
        CheckConstraint(
            "purpose IN ('campaign_updates', 'interest_segmentation')",
            name="ck_consent_events_supported_purpose",
        ),
        Index(
            "ix_consent_events_user_purpose_id",
            "telegram_user_id",
            "purpose",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(120), nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class InterestProfile(Base):
    """Only interests explicitly declared by a user; never inferred."""

    __tablename__ = "interest_profiles"
    __table_args__ = (
        CheckConstraint(
            "telegram_user_id > 0",
            name="ck_interest_profiles_positive_user",
        ),
        CheckConstraint(
            "length(interest) BETWEEN 1 AND 64",
            name="ck_interest_profiles_interest_length",
        ),
        CheckConstraint(
            "length(normalized_interest) BETWEEN 1 AND 64",
            name="ck_interest_profiles_normalized_length",
        ),
        UniqueConstraint(
            "telegram_user_id",
            "normalized_interest",
            name="uq_interest_profiles_user_interest",
        ),
        Index("ix_interest_profiles_normalized_interest", "normalized_interest"),
        Index("ix_interest_profiles_user_id", "telegram_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    interest: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_interest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class DiscoverySource(Base):
    """Operator-approved public RSS/Atom source; no arbitrary crawling."""

    __tablename__ = "discovery_sources"
    __table_args__ = (
        UniqueConstraint("feed_url", name="uq_discovery_sources_feed_url"),
        CheckConstraint(
            "length(label) BETWEEN 1 AND 100",
            name="ck_discovery_sources_label_length",
        ),
        CheckConstraint(
            "length(host) BETWEEN 1 AND 253",
            name="ck_discovery_sources_host_length",
        ),
        Index("ix_discovery_sources_enabled", "enabled"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    feed_url: Mapped[str] = mapped_column(String(512), nullable=False)
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_imported_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    object_type: Mapped[str | None] = mapped_column(String(80))
    object_id: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
