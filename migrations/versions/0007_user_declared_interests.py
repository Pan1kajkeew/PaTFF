"""Store only user-declared interests for consented topic segmentation."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_user_declared_interests"
down_revision: str | None = "0006_campaign_cleanup_states"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "interest_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("interest", sa.String(length=64), nullable=False),
        sa.Column("normalized_interest", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "telegram_user_id > 0",
            name="ck_interest_profiles_positive_user",
        ),
        sa.CheckConstraint(
            "length(interest) BETWEEN 1 AND 64",
            name="ck_interest_profiles_interest_length",
        ),
        sa.CheckConstraint(
            "length(normalized_interest) BETWEEN 1 AND 64",
            name="ck_interest_profiles_normalized_length",
        ),
        sa.UniqueConstraint(
            "telegram_user_id",
            "normalized_interest",
            name="uq_interest_profiles_user_interest",
        ),
    )
    op.create_index(
        "ix_interest_profiles_normalized_interest",
        "interest_profiles",
        ["normalized_interest"],
    )
    op.create_index(
        "ix_interest_profiles_user_id",
        "interest_profiles",
        ["telegram_user_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT COUNT(*) FROM interest_profiles")
    ).scalar_one()
    if rows:
        raise RuntimeError(
            "Cannot downgrade while declared interests exist; preserve user-provided data "
            "and use a forward migration."
        )
    op.drop_index("ix_interest_profiles_user_id", table_name="interest_profiles")
    op.drop_index(
        "ix_interest_profiles_normalized_interest",
        table_name="interest_profiles",
    )
    op.drop_table("interest_profiles")
