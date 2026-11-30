"""Persist tenant ownership and private object keys on operational attachments."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0053"
down_revision = "20261128_0052"
branch_labels = None
depends_on = None

TABLE = "operational_attachments"
LEGACY = "00000000-0000-4000-8000-000000000301"
ACTOR_EVENT = "uq_operational_attachments__recorded_by_event_id"
PARENT_KEYS = {
    "order_id": "orders",
    "trip_id": "trips",
    "delivery_id": "deliveries",
    "occurrence_id": "occurrences",
    "recorded_by": "organization_memberships",
    "revoked_by": "organization_memberships",
}


def _lock_sources() -> None:
    op.execute(
        sa.text("""
        LOCK TABLE orders, trips, deliveries, occurrences,
            organization_memberships, operational_attachments IN SHARE ROW EXCLUSIVE MODE
    """)
    )


def _constraint(column: str) -> str:
    return f"fk_operational_attachments__org_{column}"


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g09b$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM operational_attachments AS a
                LEFT JOIN orders AS o ON o.id = a.order_id
                LEFT JOIN trips AS t ON t.id = a.trip_id
                LEFT JOIN deliveries AS d ON d.id = a.delivery_id
                LEFT JOIN occurrences AS c ON c.id = a.occurrence_id
                LEFT JOIN organization_memberships AS author
                    ON author.user_id = a.recorded_by AND author.organization_id = '{LEGACY}'
                LEFT JOIN organization_memberships AS revoker
                    ON revoker.user_id = a.revoked_by AND revoker.organization_id = '{LEGACY}'
                WHERE num_nonnulls(a.order_id, a.trip_id, a.delivery_id, a.occurrence_id) <> 1
                    OR COALESCE(o.organization_id, t.organization_id, d.organization_id, c.organization_id)
                        IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
                    OR author.user_id IS NULL
                    OR (a.revoked_by IS NOT NULL AND revoker.user_id IS NULL)
            ) THEN
                RAISE EXCEPTION 'G09-B attachment ownership or actor membership cannot be proven';
            END IF;
        END
        $loadx_g09b$;
    """)
    )
    op.add_column(
        TABLE,
        sa.Column(
            "organization_id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text(f"'{LEGACY}'"),
        ),
    )
    op.alter_column(TABLE, "organization_id", server_default=None)
    op.add_column(TABLE, sa.Column("storage_key", sa.Uuid()))
    op.execute(sa.text("UPDATE operational_attachments SET storage_key = id"))
    op.alter_column(TABLE, "storage_key", nullable=False)
    op.create_unique_constraint(
        "uq_operational_attachments__storage_key", TABLE, ["storage_key"]
    )
    op.create_unique_constraint(
        "uq_operational_attachments__organization_id", TABLE, ["organization_id", "id"]
    )
    op.create_check_constraint(
        op.f("ck_operational_attachments__legacy_storage_key"),
        TABLE,
        sa.text(f"storage_key <> id OR organization_id = '{LEGACY}'"),
    )
    op.drop_constraint(ACTOR_EVENT, TABLE, type_="unique")
    op.create_unique_constraint(
        ACTOR_EVENT, TABLE, ["organization_id", "recorded_by", "event_id"]
    )
    for column, parent in PARENT_KEYS.items():
        target = "user_id" if parent == "organization_memberships" else "id"
        op.create_foreign_key(
            _constraint(column),
            TABLE,
            parent,
            ["organization_id", column],
            ["organization_id", target],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g09b$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM operational_attachments
                WHERE organization_id <> CAST('{LEGACY}' AS uuid) OR storage_key <> id
            ) THEN
                RAISE EXCEPTION 'G09-B attachment downgrade refused: scoped ownership or object keys cannot be collapsed';
            END IF;
        END
        $loadx_g09b$;
    """)
    )
    for column in reversed(PARENT_KEYS):
        op.drop_constraint(_constraint(column), TABLE, type_="foreignkey")
    op.drop_constraint(ACTOR_EVENT, TABLE, type_="unique")
    op.create_unique_constraint(ACTOR_EVENT, TABLE, ["recorded_by", "event_id"])
    op.drop_constraint(
        op.f("ck_operational_attachments__legacy_storage_key"), TABLE, type_="check"
    )
    op.drop_constraint(
        "uq_operational_attachments__organization_id", TABLE, type_="unique"
    )
    op.drop_constraint("uq_operational_attachments__storage_key", TABLE, type_="unique")
    op.drop_column(TABLE, "storage_key")
    op.drop_column(TABLE, "organization_id")
