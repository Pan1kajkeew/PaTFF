"""Add provenance and verification metadata to the public community catalog."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_community_provenance"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "communities",
        sa.Column("source_reference", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "communities",
        sa.Column(
            "verification_status",
            sa.String(length=24),
            nullable=False,
            server_default="pending",
        ),
    )
    op.add_column(
        "communities",
        sa.Column("verification_evidence_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "communities",
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "communities",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE communities SET updated_at = created_at WHERE updated_at IS NULL"
    )
    with op.batch_alter_table("communities") as batch_op:
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
    op.create_index(
        "ix_communities_verification_status",
        "communities",
        ["verification_status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_communities_verification_status",
        table_name="communities",
    )
    op.drop_column("communities", "updated_at")
    op.drop_column("communities", "last_verified_at")
    op.drop_column("communities", "verification_evidence_url")
    op.drop_column("communities", "verification_status")
    op.drop_column("communities", "source_reference")
