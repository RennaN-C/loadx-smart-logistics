"""G07-B: prove delivery ownership through the trip, order and optional part."""

import sqlalchemy as sa
from alembic import op

revision = "20261128_0050"
down_revision = "20261126_0049"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"
DELIVERY_KEY = "uq_deliveries__organization_id"
PART_KEY = "uq_load_distribution_parts__organization_id"
PARENTS = (
    ("fk_deliveries__organizations", "organizations", ["organization_id"], ["id"]),
    (
        "fk_deliveries__organization_trip",
        "trips",
        ["organization_id", "trip_id"],
        ["organization_id", "id"],
    ),
    (
        "fk_deliveries__organization_order",
        "orders",
        ["organization_id", "order_id"],
        ["organization_id", "id"],
    ),
    (
        "fk_deliveries__organization_part",
        "load_distribution_parts",
        ["organization_id", "distribution_part_id"],
        ["organization_id", "id"],
    ),
)


def _lock_sources() -> None:
    op.execute(
        sa.text(
            "LOCK TABLE deliveries, trips, orders, load_distribution_parts IN SHARE ROW EXCLUSIVE MODE"
        )
    )


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07b$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM deliveries AS delivery
                LEFT JOIN trips AS trip ON trip.id = delivery.trip_id
                LEFT JOIN orders AS ord ON ord.id = delivery.order_id
                LEFT JOIN load_distribution_parts AS part ON part.id = delivery.distribution_part_id
                WHERE trip.organization_id IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
                   OR ord.organization_id IS DISTINCT FROM trip.organization_id
                   OR (delivery.distribution_part_id IS NOT NULL AND (
                       part.organization_id IS DISTINCT FROM trip.organization_id
                       OR part.load_plan_id IS DISTINCT FROM trip.load_plan_id
                   ))
            ) THEN
                RAISE EXCEPTION 'G07-B upgrade refused: missing, crossed or non-legacy delivery ownership.';
            END IF;
        END
        $loadx_g07b$;
    """)
    )
    op.add_column(
        "deliveries",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text(f"'{LEGACY}'"),
        ),
    )
    op.alter_column("deliveries", "organization_id", server_default=None)
    op.create_unique_constraint(DELIVERY_KEY, "deliveries", ["organization_id", "id"])
    op.create_unique_constraint(
        PART_KEY, "load_distribution_parts", ["organization_id", "id"]
    )
    for name, parent, source_columns, target_columns in PARENTS:
        op.create_foreign_key(
            name,
            "deliveries",
            parent,
            source_columns,
            target_columns,
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07b$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM deliveries
                WHERE organization_id <> CAST('{LEGACY}' AS uuid)
            ) THEN
                RAISE EXCEPTION 'G07-B downgrade refused: non-legacy deliveries cannot be collapsed.';
            END IF;
        END
        $loadx_g07b$;
    """)
    )
    for name, *_ in reversed(PARENTS):
        op.drop_constraint(name, "deliveries", type_="foreignkey")
    op.drop_constraint(PART_KEY, "load_distribution_parts", type_="unique")
    op.drop_constraint(DELIVERY_KEY, "deliveries", type_="unique")
    op.drop_column("deliveries", "organization_id")
