"""Persist organization ownership across operational notifications and outbox."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0056"
down_revision = "20261129_0055"
branch_labels = None
depends_on = None

TABLES = (
    "operational_notifications",
    "notification_recipients",
    "outbox_events",
    "outbox_attempts",
    "outbox_retry_commands",
)
LEGACY = "00000000-0000-4000-8000-000000000301"


def _lock() -> None:
    op.execute(
        sa.text("""
        LOCK TABLE trips, drivers, occurrences, status_history,
            organization_memberships, operational_notifications,
            notification_recipients, outbox_events, outbox_attempts,
            outbox_retry_commands IN SHARE ROW EXCLUSIVE MODE
    """)
    )


def _fk(
    table: str, suffix: str, target: str, source: list[str], columns: list[str]
) -> None:
    op.create_foreign_key(
        f"fk_{table}__{suffix}",
        table,
        target,
        source,
        columns,
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    _lock()
    op.execute(
        sa.text("""
        DO $check$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM operational_notifications AS n
                JOIN trips AS t ON t.id = n.trip_id
                LEFT JOIN drivers AS d ON d.id = n.recipient_driver_id
                LEFT JOIN occurrences AS o ON o.id = n.occurrence_id
                LEFT JOIN status_history AS h ON h.id = n.status_history_id
                WHERE d.organization_id IS DISTINCT FROM t.organization_id
                   OR (n.occurrence_id IS NOT NULL AND o.organization_id IS DISTINCT FROM t.organization_id)
                   OR (n.status_history_id IS NOT NULL AND h.organization_id IS DISTINCT FROM t.organization_id)
            ) THEN
                RAISE EXCEPTION 'G10 notification source ownership cannot be proven';
            END IF;
        END
        $check$;
    """)
    )
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "organization_id",
                sa.Uuid(),
                server_default=sa.text(f"'{LEGACY}'")
                if table == "outbox_attempts"
                else None,
            ),
        )
    op.execute(
        sa.text("""
        UPDATE operational_notifications AS n SET organization_id = t.organization_id
        FROM trips AS t WHERE t.id = n.trip_id;
        UPDATE notification_recipients AS r SET organization_id = n.organization_id
        FROM operational_notifications AS n WHERE n.id = r.notification_id;
        UPDATE outbox_events AS e SET organization_id = n.organization_id
        FROM operational_notifications AS n WHERE n.id = e.notification_id;
        UPDATE outbox_retry_commands AS c SET organization_id = e.organization_id
        FROM outbox_events AS e WHERE e.id = c.outbox_event_id;
    """)
    )
    for table in TABLES:
        op.alter_column(table, "organization_id", nullable=False)
        if table == "outbox_attempts":
            op.alter_column(table, "organization_id", server_default=None)
        _fk(table, "organizations", "organizations", ["organization_id"], ["id"])
    op.create_unique_constraint(
        "uq_operational_notifications__organization_id",
        "operational_notifications",
        ["organization_id", "id"],
    )
    op.create_unique_constraint(
        "uq_outbox_events__organization_id", "outbox_events", ["organization_id", "id"]
    )
    _fk(
        "operational_notifications",
        "organization_trip",
        "trips",
        ["organization_id", "trip_id"],
        ["organization_id", "id"],
    )
    _fk(
        "operational_notifications",
        "organization_driver",
        "drivers",
        ["organization_id", "recipient_driver_id"],
        ["organization_id", "id"],
    )
    _fk(
        "operational_notifications",
        "organization_occurrence",
        "occurrences",
        ["organization_id", "occurrence_id"],
        ["organization_id", "id"],
    )
    _fk(
        "operational_notifications",
        "organization_history",
        "status_history",
        ["organization_id", "status_history_id"],
        ["organization_id", "id"],
    )
    _fk(
        "notification_recipients",
        "organization_notification",
        "operational_notifications",
        ["organization_id", "notification_id"],
        ["organization_id", "id"],
    )
    _fk(
        "notification_recipients",
        "organization_user",
        "organization_memberships",
        ["organization_id", "user_id"],
        ["organization_id", "user_id"],
    )
    _fk(
        "outbox_events",
        "organization_notification",
        "operational_notifications",
        ["organization_id", "notification_id"],
        ["organization_id", "id"],
    )
    _fk(
        "outbox_attempts",
        "organization_event",
        "outbox_events",
        ["organization_id", "outbox_event_id"],
        ["organization_id", "id"],
    )
    _fk(
        "outbox_retry_commands",
        "organization_event",
        "outbox_events",
        ["organization_id", "outbox_event_id"],
        ["organization_id", "id"],
    )
    _fk(
        "outbox_retry_commands",
        "organization_actor",
        "organization_memberships",
        ["organization_id", "actor_id"],
        ["organization_id", "user_id"],
    )


def downgrade() -> None:
    _lock()
    for table in TABLES:
        op.execute(
            sa.text(f"""
            DO $guard$
            BEGIN
                IF EXISTS (SELECT 1 FROM {table} WHERE organization_id <> CAST('{LEGACY}' AS uuid)) THEN
                    RAISE EXCEPTION 'G10 downgrade refused: non-legacy rows cannot be collapsed';
                END IF;
            END $guard$;
        """)
        )
    for table, suffixes in (
        ("outbox_retry_commands", ("organization_actor", "organization_event")),
        ("outbox_attempts", ("organization_event",)),
        ("outbox_events", ("organization_notification",)),
        ("notification_recipients", ("organization_user", "organization_notification")),
        (
            "operational_notifications",
            (
                "organization_history",
                "organization_occurrence",
                "organization_driver",
                "organization_trip",
            ),
        ),
    ):
        for suffix in suffixes:
            op.drop_constraint(f"fk_{table}__{suffix}", table, type_="foreignkey")
    op.drop_constraint(
        "uq_outbox_events__organization_id", "outbox_events", type_="unique"
    )
    op.drop_constraint(
        "uq_operational_notifications__organization_id",
        "operational_notifications",
        type_="unique",
    )
    for table in reversed(TABLES):
        op.drop_constraint(f"fk_{table}__organizations", table, type_="foreignkey")
        op.drop_column(table, "organization_id")
