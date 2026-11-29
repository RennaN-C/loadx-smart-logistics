"""Persist occurrence ownership and enforce its exact delivery/visit relation."""

import sqlalchemy as sa
from alembic import op

revision = "20261128_0052"
down_revision = "20261128_0051"
branch_labels = None
depends_on = None

TABLE = "occurrences"


def _lock_parents() -> None:
    op.execute(
        sa.text("LOCK TABLE trips, deliveries, occurrences IN ACCESS EXCLUSIVE MODE")
    )


def upgrade() -> None:
    _lock_parents()
    op.execute(
        sa.text("""
        DO $loadx_g08b$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM occurrences AS o
                LEFT JOIN trips AS t ON t.id = o.trip_id
                LEFT JOIN deliveries AS d ON d.id = o.delivery_id
                WHERE t.organization_id IS NULL
                   OR (o.delivery_id IS NOT NULL AND (
                       d.id IS NULL OR d.trip_id IS DISTINCT FROM t.id
                       OR d.organization_id IS DISTINCT FROM t.organization_id
                   ))
            ) THEN
                RAISE EXCEPTION 'G08-B occurrence ownership cannot be proven';
            END IF;
        END
        $loadx_g08b$;
    """)
    )
    op.add_column(TABLE, sa.Column("organization_id", sa.Uuid()))
    op.execute(
        sa.text("""
        UPDATE occurrences AS o SET organization_id = t.organization_id
        FROM trips AS t WHERE t.id = o.trip_id
    """)
    )
    op.alter_column(TABLE, "organization_id", nullable=False)
    op.create_unique_constraint(
        "uq_occurrences__organization_id", TABLE, ["organization_id", "id"]
    )
    op.create_foreign_key(
        "fk_occurrences__organizations",
        TABLE,
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_occurrences__organization_trip",
        TABLE,
        "trips",
        ["organization_id", "trip_id"],
        ["organization_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_occurrences__organization_delivery_trip",
        TABLE,
        "deliveries",
        ["organization_id", "delivery_id", "trip_id"],
        ["organization_id", "id", "trip_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    _lock_parents()
    op.drop_constraint(
        "fk_occurrences__organization_delivery_trip", TABLE, type_="foreignkey"
    )
    op.drop_constraint("fk_occurrences__organization_trip", TABLE, type_="foreignkey")
    op.drop_constraint("fk_occurrences__organizations", TABLE, type_="foreignkey")
    op.drop_constraint("uq_occurrences__organization_id", TABLE, type_="unique")
    op.drop_column(TABLE, "organization_id")
