"""Persist administrative audit ownership and validate polymorphic origins."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0059"
down_revision = "20261129_0058"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"


def _functions() -> None:
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_audit_entity_matches(kind text, entity uuid, owner uuid)
        RETURNS boolean LANGUAGE plpgsql AS $$
        DECLARE source_table text;
        DECLARE matched boolean;
        BEGIN
            IF kind = 'USER' THEN
                RETURN EXISTS (SELECT 1 FROM organization_memberships
                    WHERE organization_id = owner AND user_id = entity);
            END IF;
            IF kind = 'COMPANY_PROFILE' THEN
                RETURN owner = '00000000-0000-4000-8000-000000000301'
                    AND EXISTS (SELECT 1 FROM company_profiles WHERE id = entity);
            END IF;
            IF kind = 'DRIVER_DOCUMENT_TYPE' AND
                entity = '00000000-0000-4000-8000-000000000102' THEN
                RETURN owner = '00000000-0000-4000-8000-000000000301'
                    AND EXISTS (SELECT 1 FROM driver_document_types WHERE id = entity);
            END IF;
            source_table := CASE kind
                WHEN 'CUSTOMER' THEN 'customers'
                WHEN 'PRODUCT' THEN 'products'
                WHEN 'TRUCK' THEN 'trucks'
                WHEN 'DRIVER' THEN 'drivers'
                WHEN 'CUSTOMER_ADDRESS' THEN 'customer_addresses'
                WHEN 'TRUCK_MAINTENANCE' THEN 'truck_maintenances'
                WHEN 'TRUCK_DOCUMENT' THEN 'truck_documents'
                WHEN 'TRUCK_DOCUMENT_POLICY' THEN 'truck_document_policies'
                WHEN 'DRIVER_DOCUMENT' THEN 'driver_documents'
                WHEN 'DRIVER_DOCUMENT_POLICY' THEN 'driver_document_policies'
                WHEN 'DRIVER_DOCUMENT_TYPE' THEN 'driver_document_types'
                WHEN 'ATTACHMENT' THEN 'operational_attachments'
                WHEN 'REGISTRATION_IMPORT' THEN 'registration_imports'
                WHEN 'ACCESS_PROFILE' THEN 'access_profiles'
                WHEN 'OUTBOX_EVENT' THEN 'outbox_events'
                ELSE NULL
            END;
            IF source_table IS NULL THEN RETURN false; END IF;
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I WHERE id = $1 AND organization_id = $2)', source_table)
                INTO matched USING entity, owner;
            RETURN matched;
        END $$;
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_guard_audit_entity() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT loadx_audit_entity_matches(NEW.entity_type, NEW.entity_id, NEW.organization_id) THEN
                RAISE EXCEPTION 'audit entity ownership mismatch'
                    USING ERRCODE = '23514', CONSTRAINT = 'ck_audit_events__organization_entity';
            END IF;
            RETURN NEW;
        END $$;
    """)
    )


def upgrade() -> None:
    op.execute(
        "LOCK TABLE audit_events, organization_memberships IN SHARE ROW EXCLUSIVE MODE"
    )
    _functions()
    op.execute(
        sa.text(f"""
        DO $guard$ BEGIN
            IF EXISTS (
                SELECT 1 FROM audit_events AS a
                WHERE NOT EXISTS (
                    SELECT 1 FROM organization_memberships AS m
                    WHERE m.organization_id = '{LEGACY}' AND m.user_id = a.actor_id
                ) OR NOT loadx_audit_entity_matches(a.entity_type, a.entity_id, '{LEGACY}')
            ) THEN RAISE EXCEPTION 'historical audit ownership cannot be proven'; END IF;
        END $guard$;
    """)
    )
    op.add_column("audit_events", sa.Column("organization_id", sa.Uuid()))
    op.execute(sa.text(f"UPDATE audit_events SET organization_id = '{LEGACY}'"))
    op.alter_column("audit_events", "organization_id", nullable=False)
    op.create_foreign_key(
        "fk_audit_events__organizations",
        "audit_events",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_audit_events__organization_actor",
        "audit_events",
        "organization_memberships",
        ["organization_id", "actor_id"],
        ["organization_id", "user_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_audit_events__organization_created",
        "audit_events",
        ["organization_id", "created_at", "id"],
    )
    op.execute("""
        CREATE TRIGGER audit_events_organization_entity
        BEFORE INSERT OR UPDATE OF organization_id, entity_type, entity_id ON audit_events
        FOR EACH ROW EXECUTE FUNCTION loadx_guard_audit_entity()
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE audit_events IN SHARE ROW EXCLUSIVE MODE")
    op.execute(
        sa.text(f"""
        DO $guard$ BEGIN
          IF EXISTS (SELECT 1 FROM audit_events WHERE organization_id <> '{LEGACY}') THEN
            RAISE EXCEPTION 'audit downgrade refused: nonlegacy rows exist';
          END IF;
        END $guard$;
    """)
    )
    op.execute("DROP TRIGGER audit_events_organization_entity ON audit_events")
    op.execute("DROP FUNCTION loadx_guard_audit_entity()")
    op.execute("DROP FUNCTION loadx_audit_entity_matches(text, uuid, uuid)")
    op.drop_index("ix_audit_events__organization_created", table_name="audit_events")
    op.drop_constraint(
        "fk_audit_events__organization_actor", "audit_events", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_audit_events__organizations", "audit_events", type_="foreignkey"
    )
    op.drop_column("audit_events", "organization_id")
