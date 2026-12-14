"""Add explicit in-progress campaign cleanup states."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_campaign_cleanup_states"
down_revision: str | None = "0005_invite_link_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.drop_constraint("ck_campaigns_status", type_="check")
        batch_op.create_check_constraint(
            "ck_campaigns_status",
            "status IN ('draft', 'active', 'pausing', 'paused', "
            "'archiving', 'archived')",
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
            "Cannot downgrade campaign cleanup states while owned invite links exist; "
            "preserve creator attribution and use a forward migration."
        )

    unfinished = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM campaigns "
            "WHERE status IN ('pausing', 'archiving')"
        )
    ).scalar_one()
    if unfinished:
        raise RuntimeError(
            "Cannot downgrade campaign cleanup states while a campaign is "
            "pausing or archiving. Finish external invite-link revocation first."
        )

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.drop_constraint("ck_campaigns_status", type_="check")
        batch_op.create_check_constraint(
            "ck_campaigns_status",
            "status IN ('draft', 'active', 'paused', 'archived')",
        )
