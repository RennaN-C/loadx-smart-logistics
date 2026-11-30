"""Persist delivery evidence scope from the exact receipt and delivery."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0055"
down_revision = "20261129_0054"
branch_labels = None
depends_on = None

TABLE = "delivery_evidences"
LEGACY = "00000000-0000-4000-8000-000000000301"
ACTOR_EVENT = "uq_delivery_evidences__recorded_by_event_id"
FOREIGN_KEYS = (
    ("fk_delivery_evidences__org_delivery", "deliveries", "delivery_id", "id"),
    ("fk_delivery_evidences__org_receipt", "status_history", "receipt_id", "id"),
    (
        "fk_delivery_evidences__org_author",
        "organization_memberships",
        "recorded_by",
        "user_id",
    ),
    (
        "fk_delivery_evidences__org_revoker",
        "organization_memberships",
        "revoked_by",
        "user_id",
    ),
)


def _lock_sources() -> None:
    op.execute(
        sa.text("""
        LOCK TABLE deliveries, status_history, organization_memberships, delivery_evidences
            IN SHARE ROW EXCLUSIVE MODE
    """)
    )


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $preflight$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM delivery_evidences AS e
                LEFT JOIN deliveries AS d ON d.id=e.delivery_id
                LEFT JOIN status_history AS h ON h.id=e.receipt_id
                LEFT JOIN organization_memberships AS author
                    ON author.organization_id=d.organization_id AND author.user_id=e.recorded_by
                LEFT JOIN organization_memberships AS revoker
                    ON revoker.organization_id=d.organization_id AND revoker.user_id=e.revoked_by
                WHERE d.organization_id IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
                   OR h.organization_id IS DISTINCT FROM d.organization_id
                   OR h.entity_type IS DISTINCT FROM 'DELIVERY'
                   OR h.entity_id IS DISTINCT FROM d.id
                   OR h.new_status IS DISTINCT FROM 'DELIVERED'
                   OR author.user_id IS NULL
                   OR (e.revoked_by IS NOT NULL AND revoker.user_id IS NULL)
            ) THEN
                RAISE EXCEPTION 'G08 delivery evidence receipt or membership ownership cannot be proven';
            END IF;
        END
        $preflight$;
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
    op.execute(sa.text("UPDATE delivery_evidences SET storage_key=id"))
    op.alter_column(TABLE, "storage_key", nullable=False)
    op.create_unique_constraint(
        "uq_delivery_evidences__storage_key", TABLE, ["storage_key"]
    )
    op.create_check_constraint(
        op.f("ck_delivery_evidences__legacy_storage_key"),
        TABLE,
        sa.text(f"storage_key <> id OR organization_id = '{LEGACY}'"),
    )
    op.drop_constraint(ACTOR_EVENT, TABLE, type_="unique")
    op.create_unique_constraint(
        ACTOR_EVENT, TABLE, ["organization_id", "recorded_by", "event_id"]
    )
    for name, parent, source, target in FOREIGN_KEYS:
        op.create_foreign_key(
            name,
            TABLE,
            parent,
            ["organization_id", source],
            ["organization_id", target],
            ondelete="RESTRICT",
        )
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_validate_delivery_evidence_receipt() RETURNS trigger
        LANGUAGE plpgsql AS $validate$
        BEGIN
            PERFORM 1 FROM status_history AS h
              WHERE h.id=NEW.receipt_id AND h.organization_id=NEW.organization_id
                AND h.entity_type='DELIVERY' AND h.entity_id=NEW.delivery_id
                AND h.new_status='DELIVERED'
              FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Evidence requires the exact completed delivery receipt'
                    USING ERRCODE='23503', CONSTRAINT='fk_delivery_evidences__exact_receipt';
            END IF;
            RETURN NEW;
        END
        $validate$;
        CREATE TRIGGER validate_delivery_evidence_receipt
            BEFORE INSERT OR UPDATE OF organization_id, delivery_id, receipt_id
            ON delivery_evidences FOR EACH ROW EXECUTE FUNCTION loadx_validate_delivery_evidence_receipt();
    """)
    )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $guard$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM delivery_evidences
                WHERE organization_id <> CAST('{LEGACY}' AS uuid) OR storage_key <> id
            ) THEN
                RAISE EXCEPTION 'Evidence downgrade refused: organization or scoped object keys would be lost';
            END IF;
        END
        $guard$;
    """)
    )
    op.execute(
        sa.text("DROP TRIGGER validate_delivery_evidence_receipt ON delivery_evidences")
    )
    op.execute(sa.text("DROP FUNCTION loadx_validate_delivery_evidence_receipt()"))
    for name, *_ in reversed(FOREIGN_KEYS):
        op.drop_constraint(name, TABLE, type_="foreignkey")
    op.drop_constraint(ACTOR_EVENT, TABLE, type_="unique")
    op.create_unique_constraint(ACTOR_EVENT, TABLE, ["recorded_by", "event_id"])
    op.drop_constraint(
        op.f("ck_delivery_evidences__legacy_storage_key"), TABLE, type_="check"
    )
    op.drop_constraint("uq_delivery_evidences__storage_key", TABLE, type_="unique")
    op.drop_column(TABLE, "storage_key")
    op.drop_column(TABLE, "organization_id")
