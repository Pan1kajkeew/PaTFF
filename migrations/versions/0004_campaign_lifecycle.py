"""Add reviewed campaign lifecycle and destination verification metadata."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_campaign_lifecycle"
down_revision: str | None = "0003_consent_event_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    unsupported_statuses = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM campaigns "
            "WHERE status NOT IN ('draft', 'reviewed', 'paused', 'archived')"
        )
    ).scalar_one()
    if unsupported_statuses:
        raise RuntimeError(
            "Cannot migrate campaigns: existing rows contain statuses outside "
            "draft/reviewed/paused/archived. Review the existing campaign state "
            "before retrying; no campaign rows have been modified."
        )

    op.add_column(
        "campaigns",
        sa.Column(
            "purpose",
            sa.String(length=40),
            nullable=False,
            server_default="campaign_updates",
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column("created_by_telegram_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("destination_title", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("destination_type", sa.String(length=24), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("destination_username", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("destination_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("destination_verified_by_telegram_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("reviewed_by_telegram_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.execute(
        "UPDATE campaigns SET updated_at = created_at WHERE updated_at IS NULL"
    )
    op.create_check_constraint(
        "ck_campaigns_nonzero_target_chat",
        "campaigns",
        "target_chat_id <> 0",
    )
    op.create_check_constraint(
        "ck_campaigns_lifecycle_status",
        "campaigns",
        "status IN ('draft', 'reviewed', 'paused', 'archived')",
    )
    op.create_check_constraint(
        "ck_campaigns_supported_purpose",
        "campaigns",
        "purpose = 'campaign_updates'",
    )
    op.create_index(
        "ix_campaigns_status_created_at",
        "campaigns",
        ["status", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    link_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM invite_links")
    ).scalar_one()
    if link_count:
        raise RuntimeError(
            "Cannot downgrade campaign lifecycle while invite links exist; "
            "preserve campaign attribution history and use a forward migration."
        )

    op.drop_index("ix_campaigns_status_created_at", table_name="campaigns")
    op.drop_constraint(
        "ck_campaigns_supported_purpose", "campaigns", type_="check"
    )
    op.drop_constraint("ck_campaigns_lifecycle_status", "campaigns", type_="check")
    op.drop_constraint(
        "ck_campaigns_nonzero_target_chat", "campaigns", type_="check"
    )
    for column in (
        "updated_at",
        "archived_at",
        "paused_at",
        "reviewed_by_telegram_id",
        "reviewed_at",
        "destination_verified_by_telegram_id",
        "destination_verified_at",
        "destination_username",
        "destination_type",
        "destination_title",
        "created_by_telegram_id",
        "purpose",
    ):
        op.drop_column("campaigns", column)
