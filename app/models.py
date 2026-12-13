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
            "status IN ('draft', 'reviewed', 'paused', 'archived')",
            name="ck_campaigns_lifecycle_status",
        ),
        CheckConstraint(
            "purpose = 'campaign_updates'",
            name="ck_campaigns_supported_purpose",
        ),
        CheckConstraint(
            "destination_type IS NULL OR destination_type IN ('group', 'supergroup', 'channel')",
            name="ck_campaigns_destination_type",
        ),
        CheckConstraint(
            "(destination_verified_at IS NULL AND destination_verified_by_telegram_id IS NULL) "
            "OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND destination_verified_by_telegram_id > 0)",
            name="ck_campaigns_destination_proof_pair",
        ),
        CheckConstraint(
            "(reviewed_at IS NULL AND reviewed_by_telegram_id IS NULL) "
            "OR (reviewed_at IS NOT NULL AND reviewed_by_telegram_id IS NOT NULL "
            "AND reviewed_by_telegram_id > 0)",
            name="ck_campaigns_review_proof_pair",
        ),
        CheckConstraint(
            "status != 'reviewed' OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND reviewed_at IS NOT NULL AND reviewed_by_telegram_id IS NOT NULL)",
            name="ck_campaigns_reviewed_requires_proof",
        ),
        CheckConstraint(
            "created_by_telegram_id IS NULL OR created_by_telegram_id > 0",
            name="ck_campaigns_positive_creator",
        ),
        Index("ix_campaigns_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    target_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(
        String(40), nullable=False, default="campaign_updates",
        server_default="campaign_updates"
    )
    created_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    destination_title: Mapped[str | None] = mapped_column(String(255))
    destination_type: Mapped[str | None] = mapped_column(String(24))
    destination_username: Mapped[str | None] = mapped_column(String(64))
    destination_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    destination_verified_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default="draft"
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class InviteLink(Base):
    __tablename__ = "invite_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), nullable=False)
    invite_url: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    creates_join_request: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    object_type: Mapped[str | None] = mapped_column(String(80))
    object_id: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
