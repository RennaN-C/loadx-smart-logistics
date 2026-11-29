"""Persist history ownership from the polymorphic resource, not the actor."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0054"
down_revision = "20261129_0053"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"
TABLE = "status_history"


def _lock_sources() -> None:
    op.execute(
        sa.text("""
        LOCK TABLE orders, load_plans, trips, deliveries, load_distributions,
            load_distribution_parts, organization_memberships, status_history
            IN SHARE ROW EXCLUSIVE MODE
    """)
    )


def upgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_status_history_owner(kind text, entity uuid) RETURNS uuid
        LANGUAGE plpgsql AS $owner$
        DECLARE owner_id uuid;
        BEGIN
            CASE kind
                WHEN 'ORDER' THEN SELECT organization_id INTO owner_id FROM orders WHERE id=entity FOR SHARE;
                WHEN 'LOAD_PLAN' THEN SELECT organization_id INTO owner_id FROM load_plans WHERE id=entity FOR SHARE;
                WHEN 'TRIP' THEN SELECT organization_id INTO owner_id FROM trips WHERE id=entity FOR SHARE;
                WHEN 'DELIVERY' THEN SELECT organization_id INTO owner_id FROM deliveries WHERE id=entity FOR SHARE;
                WHEN 'LOAD_DISTRIBUTION' THEN SELECT organization_id INTO owner_id FROM load_distributions WHERE id=entity FOR SHARE;
                WHEN 'LOAD_DISTRIBUTION_PART' THEN SELECT organization_id INTO owner_id FROM load_distribution_parts WHERE id=entity FOR SHARE;
                ELSE RETURN NULL;
            END CASE;
            RETURN owner_id;
        END
        $owner$;
    """)
    )
    op.execute(
        sa.text(f"""
        DO $preflight$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM status_history AS h
                LEFT JOIN organization_memberships AS m
                    ON m.organization_id = '{LEGACY}' AND m.user_id = h.changed_by
                WHERE loadx_status_history_owner(h.entity_type, h.entity_id)
                    IS DISTINCT FROM CAST('{LEGACY}' AS uuid)
                    OR (h.changed_by IS NOT NULL AND m.user_id IS NULL)
            ) THEN
                RAISE EXCEPTION 'Operational history source or actor membership cannot be proven';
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
    op.create_unique_constraint(
        "uq_status_history__organization_id", TABLE, ["organization_id", "id"]
    )
    op.create_foreign_key(
        "fk_status_history__organizations",
        TABLE,
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_status_history__org_actor",
        TABLE,
        "organization_memberships",
        ["organization_id", "changed_by"],
        ["organization_id", "user_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_status_history__organization_entity",
        TABLE,
        ["organization_id", "entity_type", "entity_id"],
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_validate_status_history_owner() RETURNS trigger
        LANGUAGE plpgsql AS $validate$
        BEGIN
            IF loadx_status_history_owner(NEW.entity_type, NEW.entity_id)
                IS DISTINCT FROM NEW.organization_id THEN
                RAISE EXCEPTION 'History source belongs to another organization or is missing'
                    USING ERRCODE='23503', CONSTRAINT='fk_status_history__organization_source';
            END IF;
            RETURN NEW;
        END
        $validate$;
        CREATE TRIGGER validate_status_history_owner
            BEFORE INSERT OR UPDATE OF organization_id, entity_type, entity_id
            ON status_history FOR EACH ROW EXECUTE FUNCTION loadx_validate_status_history_owner();
    """)
    )


def downgrade() -> None:
    _lock_sources()
    op.execute(
        sa.text(f"""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM status_history WHERE organization_id <> CAST('{LEGACY}' AS uuid)) THEN
                RAISE EXCEPTION 'History downgrade refused: non-legacy rows cannot be collapsed';
            END IF;
        END
        $guard$;
    """)
    )
    op.execute(sa.text("DROP TRIGGER validate_status_history_owner ON status_history"))
    op.execute(sa.text("DROP FUNCTION loadx_validate_status_history_owner()"))
    op.execute(sa.text("DROP FUNCTION loadx_status_history_owner(text, uuid)"))
    op.drop_index("ix_status_history__organization_entity", table_name=TABLE)
    op.drop_constraint("fk_status_history__org_actor", TABLE, type_="foreignkey")
    op.drop_constraint("fk_status_history__organizations", TABLE, type_="foreignkey")
    op.drop_constraint("uq_status_history__organization_id", TABLE, type_="unique")
    op.drop_column(TABLE, "organization_id")
