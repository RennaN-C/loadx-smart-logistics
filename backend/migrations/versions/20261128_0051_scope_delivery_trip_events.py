"""G07-B continuation: derive immutable operational events from scoped parents."""

import sqlalchemy as sa
from alembic import op

revision = "20261128_0051"
down_revision = "20261128_0050"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"
DELIVERY_EVENT_KEY = "uq_deliveries__organization_id_trip"
EVENT_KEYS = (
    (
        "delivery_exceptions",
        "uq_delivery_exceptions__delivery_request",
        ["delivery_id", "idempotency_key"],
    ),
    (
        "trip_interruption_events",
        "uq_trip_interruption_events__request",
        ["idempotency_key"],
    ),
    ("trip_cancellations", "uq_trip_cancellations__request", ["idempotency_key"]),
)
EXCEPTION_DELIVERY_FK = "fk_delivery_exceptions__organization_delivery"


def _lock_sources() -> None:
    op.execute(
        sa.text("""
        LOCK TABLE delivery_exceptions, trip_interruption_events, trip_cancellations,
            trips, deliveries, organization_memberships IN SHARE ROW EXCLUSIVE MODE
    """)
    )


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07b$
        BEGIN
            IF EXISTS (
                WITH events AS (
                    SELECT trip_id, actor_id FROM delivery_exceptions
                    UNION ALL SELECT trip_id, actor_id FROM trip_interruption_events
                    UNION ALL SELECT trip_id, actor_id FROM trip_cancellations
                )
                SELECT 1 FROM events
                LEFT JOIN trips AS trip ON trip.id = events.trip_id
                LEFT JOIN organization_memberships AS actor
                    ON actor.user_id = events.actor_id AND actor.organization_id = trip.organization_id
                WHERE trip.organization_id IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
                    OR actor.user_id IS NULL
            ) OR EXISTS (
                SELECT 1 FROM delivery_exceptions AS event
                LEFT JOIN deliveries AS delivery ON delivery.id = event.delivery_id
                WHERE delivery.trip_id IS DISTINCT FROM event.trip_id
                    OR delivery.organization_id IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
            ) THEN
                RAISE EXCEPTION 'G07-B event upgrade refused: missing history parent, crossed or non-legacy ownership, or missing actor membership.';
            END IF;
        END
        $loadx_g07b$;
    """)
    )
    op.create_unique_constraint(
        DELIVERY_EVENT_KEY, "deliveries", ["organization_id", "id", "trip_id"]
    )
    for table, key, columns in EVENT_KEYS:
        op.add_column(
            table,
            sa.Column(
                "organization_id",
                sa.Uuid(),
                nullable=False,
                server_default=sa.text(f"'{LEGACY}'"),
            ),
        )
        op.alter_column(table, "organization_id", server_default=None)
        op.create_foreign_key(
            f"fk_{table}__organization_trip",
            table,
            "trips",
            ["organization_id", "trip_id"],
            ["organization_id", "id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            f"fk_{table}__organization_actor",
            table,
            "organization_memberships",
            ["organization_id", "actor_id"],
            ["organization_id", "user_id"],
            ondelete="RESTRICT",
        )
        op.drop_constraint(key, table, type_="unique")
        op.create_unique_constraint(key, table, ["organization_id", *columns])
    op.create_foreign_key(
        EXCEPTION_DELIVERY_FK,
        "delivery_exceptions",
        "deliveries",
        ["organization_id", "delivery_id", "trip_id"],
        ["organization_id", "id", "trip_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $loadx_g07b$
        BEGIN
            IF EXISTS (
                WITH events AS (
                    SELECT organization_id FROM delivery_exceptions
                    UNION ALL SELECT organization_id FROM trip_interruption_events
                    UNION ALL SELECT organization_id FROM trip_cancellations
                )
                SELECT 1 FROM events WHERE organization_id <> CAST('{LEGACY}' AS uuid)
            ) THEN
                RAISE EXCEPTION 'G07-B event downgrade refused: non-legacy history cannot be collapsed.';
            END IF;
        END
        $loadx_g07b$;
    """)
    )
    op.drop_constraint(EXCEPTION_DELIVERY_FK, "delivery_exceptions", type_="foreignkey")
    for table, key, columns in reversed(EVENT_KEYS):
        op.drop_constraint(f"fk_{table}__organization_actor", table, type_="foreignkey")
        op.drop_constraint(f"fk_{table}__organization_trip", table, type_="foreignkey")
        op.drop_constraint(key, table, type_="unique")
        op.create_unique_constraint(key, table, columns)
        op.drop_column(table, "organization_id")
    op.drop_constraint(DELIVERY_EVENT_KEY, "deliveries", type_="unique")
