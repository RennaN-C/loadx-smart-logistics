"""G07-A: trips inherit a proven organization from plan and driver.

The parent is the coordinated G06-B preparation after optimization ownership
expansion and contraction. Delivery/event ownership remains the next slice.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261126_0049"
down_revision = "20261126_0048"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"


def _lock_sources() -> None:
    op.execute(
        sa.text("LOCK TABLE trips, load_plans, drivers IN SHARE ROW EXCLUSIVE MODE")
    )


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07a$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM trips AS trip
                LEFT JOIN load_plans AS plan ON plan.id = trip.load_plan_id
                LEFT JOIN drivers AS driver ON driver.id = trip.driver_id
                WHERE plan.id IS NULL OR driver.id IS NULL
                    OR plan.organization_id <> driver.organization_id
                    OR plan.organization_id <> CAST('{LEGACY}' AS uuid)
            ) THEN
                RAISE EXCEPTION 'G07-A upgrade refused: missing parent, crossed or non-legacy trip ownership.';
            END IF;
        END
        $loadx_g07a$;
    """)
    )
    # A constant default preserves historical rows without UPDATE and avoids
    # firing legacy trip context/state triggers merely for adding ownership.
    op.add_column(
        "trips",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text(f"'{LEGACY}'"),
        ),
    )
    op.alter_column("trips", "organization_id", server_default=None)
    op.create_unique_constraint(
        "uq_trips__organization_id", "trips", ["organization_id", "id"]
    )
    for name, target, columns, referred in (
        ("fk_trips__organizations", "organizations", ["organization_id"], ["id"]),
        (
            "fk_trips__organization_plan",
            "load_plans",
            ["organization_id", "load_plan_id"],
            ["organization_id", "id"],
        ),
        (
            "fk_trips__organization_driver",
            "drivers",
            ["organization_id", "driver_id"],
            ["organization_id", "id"],
        ),
    ):
        op.create_foreign_key(
            name, "trips", target, columns, referred, ondelete="RESTRICT"
        )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07a$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM trips
                WHERE organization_id <> CAST('{LEGACY}' AS uuid)
            ) THEN
                RAISE EXCEPTION 'G07-A downgrade refused: non-legacy trips cannot be collapsed.';
            END IF;
        END
        $loadx_g07a$;
    """)
    )
    for name in (
        "fk_trips__organization_driver",
        "fk_trips__organization_plan",
        "fk_trips__organizations",
    ):
        op.drop_constraint(name, "trips", type_="foreignkey")
    op.drop_constraint("uq_trips__organization_id", "trips", type_="unique")
    op.drop_column("trips", "organization_id")
