"""Track invite-link ownership and support campaign-scoped listing."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_invite_link_controls"
down_revision: str | None = "0004_campaign_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invite_links",
        sa.Column("created_by_telegram_id", sa.BigInteger(), nullable=True),
    )
    with op.batch_alter_table("invite_links") as batch_op:
        batch_op.create_check_constraint(
            "ck_invite_links_positive_creator",
            "created_by_telegram_id IS NULL OR created_by_telegram_id > 0",
        )
        batch_op.create_check_constraint(
            "ck_invite_links_name_length",
            "length(name) BETWEEN 1 AND 32",
        )

    op.create_index(
        "ix_invite_links_campaign_created_at",
        "invite_links",
        ["campaign_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    owned_links = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM invite_links "
            "WHERE created_by_telegram_id IS NOT NULL"
        )
    ).scalar_one()
    if owned_links:
        raise RuntimeError(
            "Cannot downgrade invite-link controls while owned invite links exist; "
            "the migration adds creator attribution. Preserve this history and use "
            "a forward migration."
        )

    op.drop_index(
        "ix_invite_links_campaign_created_at",
        table_name="invite_links",
    )
    with op.batch_alter_table("invite_links") as batch_op:
        batch_op.drop_constraint(
            "ck_invite_links_name_length",
            type_="check",
        )
        batch_op.drop_constraint(
            "ck_invite_links_positive_creator",
            type_="check",
        )
        batch_op.drop_column("created_by_telegram_id")
