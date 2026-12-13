"""Add permission-verified campaign lifecycle metadata."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_campaign_lifecycle"
down_revision: str | None = "0003_consent_event_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    invalid_rows = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM campaigns "
            "WHERE target_chat_id >= 0 "
            "OR status NOT IN ('draft', 'active', 'paused', 'archived') "
            "OR status = 'active'"
        )
    ).scalar_one()
    if invalid_rows:
        raise RuntimeError(
            "Cannot migrate campaigns: existing rows contain a non-group/channel "
            "target, an unsupported status, or an active campaign without a "
            "permission proof. Review the rows before retrying; no campaign rows "
            "have been modified."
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
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE campaigns SET updated_at = created_at WHERE updated_at IS NULL"
    )

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=24),
            existing_nullable=False,
            server_default="draft",
        )
        batch_op.create_check_constraint(
            "ck_campaigns_negative_target_chat",
            "target_chat_id < 0",
        )
        batch_op.create_check_constraint(
            "ck_campaigns_status",
            "status IN ('draft', 'active', 'paused', 'archived')",
        )
        batch_op.create_check_constraint(
            "ck_campaigns_active_requires_destination_proof",
            "status != 'active' OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND destination_verified_by_telegram_id > 0)",
        )
        batch_op.create_check_constraint(
            "ck_campaigns_destination_proof_pair",
            "(destination_verified_at IS NULL AND destination_verified_by_telegram_id IS NULL) "
            "OR (destination_verified_at IS NOT NULL "
            "AND destination_verified_by_telegram_id IS NOT NULL "
            "AND destination_verified_by_telegram_id > 0)",
        )

    op.create_index(
        "ix_campaigns_status_created_at",
        "campaigns",
        ["status", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    campaign_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM campaigns")
    ).scalar_one()
    if campaign_count:
        raise RuntimeError(
            "Cannot downgrade campaign lifecycle while campaign records exist; "
            "the migration adds destination-permission proof and lifecycle metadata. "
            "Preserve those records and use a forward migration."
        )

    op.drop_index("ix_campaigns_status_created_at", table_name="campaigns")
    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.drop_constraint(
            "ck_campaigns_destination_proof_pair", type_="check"
        )
        batch_op.drop_constraint(
            "ck_campaigns_active_requires_destination_proof", type_="check"
        )
        batch_op.drop_constraint("ck_campaigns_status", type_="check")
        batch_op.drop_constraint(
            "ck_campaigns_negative_target_chat", type_="check"
        )
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=24),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.drop_column("updated_at")
        batch_op.drop_column("destination_verified_by_telegram_id")
        batch_op.drop_column("destination_verified_at")
