"""Create append-only purpose-specific consent event ledger."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_consent_event_ledger"
down_revision: str | None = "0002_community_provenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_append_only_guards() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            """
            CREATE TRIGGER trg_consent_events_no_update
            BEFORE UPDATE ON consent_events
            BEGIN
                SELECT RAISE(ABORT, 'consent_events is append-only');
            END;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_consent_events_no_delete
            BEFORE DELETE ON consent_events
            BEGIN
                SELECT RAISE(ABORT, 'consent_events is append-only');
            END;
            """
        )
    elif dialect == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_consent_event_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'consent_events is append-only';
            END;
            $$;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_consent_events_append_only
            BEFORE UPDATE OR DELETE ON consent_events
            FOR EACH ROW EXECUTE FUNCTION prevent_consent_event_mutation();
            """
        )
    else:
        raise RuntimeError(
            f"Append-only consent ledger is not supported on database dialect: {dialect}"
        )


def upgrade() -> None:
    bind = op.get_bind()
    invalid_legacy_rows = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM consent_records "
            "WHERE telegram_user_id <= 0 "
            "OR purpose NOT IN ('campaign_updates', 'interest_segmentation')"
        )
    ).scalar_one()
    if invalid_legacy_rows:
        raise RuntimeError(
            "Cannot migrate the consent ledger: "
            f"{invalid_legacy_rows} legacy consent row(s) have an invalid user ID "
            "or unsupported purpose. Review and resolve these rows before retrying; "
            "the legacy consent_records table has not been modified."
        )

    op.create_table(
        "consent_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(length=120), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("notice_version", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('granted', 'revoked')",
            name="ck_consent_events_event_type",
        ),
        sa.CheckConstraint(
            "telegram_user_id > 0",
            name="ck_consent_events_positive_user_id",
        ),
        sa.CheckConstraint(
            "purpose IN ('campaign_updates', 'interest_segmentation')",
            name="ck_consent_events_supported_purpose",
        ),
    )
    op.create_index(
        "ix_consent_events_user_purpose_id",
        "consent_events",
        ["telegram_user_id", "purpose", "id"],
    )

    # Keep consent_records untouched as the immutable migration source. Emit the
    # historical grant before its optional revocation so the latest event keeps
    # the same effective state, even when legacy timestamps are inconsistent.
    op.execute(
        """
        INSERT INTO consent_events
            (telegram_user_id, purpose, event_type, notice_version, source, occurred_at)
        SELECT
            telegram_user_id, purpose, 'granted', notice_version,
            'legacy_migration', consented_at
        FROM consent_records
        ORDER BY id
        """
    )
    op.execute(
        """
        INSERT INTO consent_events
            (telegram_user_id, purpose, event_type, notice_version, source, occurred_at)
        SELECT
            telegram_user_id, purpose, 'revoked', notice_version,
            'legacy_migration', revoked_at
        FROM consent_records
        WHERE revoked_at IS NOT NULL
        ORDER BY id
        """
    )
    _create_append_only_guards()


def downgrade() -> None:
    bind = op.get_bind()
    event_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM consent_events")
    ).scalar_one()
    if event_count:
        raise RuntimeError(
            "Cannot safely downgrade the consent event ledger while events exist; "
            "preserve the append-only history and use a forward migration."
        )

    dialect = bind.dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_consent_events_no_delete")
        op.execute("DROP TRIGGER IF EXISTS trg_consent_events_no_update")
    elif dialect == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_consent_events_append_only ON consent_events"
        )
        op.execute("DROP FUNCTION IF EXISTS prevent_consent_event_mutation()")
    op.drop_index(
        "ix_consent_events_user_purpose_id",
        table_name="consent_events",
    )
    op.drop_table("consent_events")
