"""Add operator-approved RSS/Atom discovery source registry."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_discovery_sources"
down_revision: str | None = "0007_user_declared_interests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "discovery_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("feed_url", sa.String(length=512), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("last_imported_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(label) BETWEEN 1 AND 100",
            name="ck_discovery_sources_label_length",
        ),
        sa.CheckConstraint(
            "length(host) BETWEEN 1 AND 253",
            name="ck_discovery_sources_host_length",
        ),
        sa.UniqueConstraint("feed_url", name="uq_discovery_sources_feed_url"),
    )
    op.create_index("ix_discovery_sources_enabled", "discovery_sources", ["enabled"])


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT COUNT(*) FROM communities WHERE source LIKE 'feed:%'")
    ).scalar_one()
    if rows:
        raise RuntimeError(
            "Cannot downgrade discovery sources while feed-imported communities exist; "
            "preserve catalog provenance and use a forward migration."
        )
    op.drop_index("ix_discovery_sources_enabled", table_name="discovery_sources")
    op.drop_table("discovery_sources")
