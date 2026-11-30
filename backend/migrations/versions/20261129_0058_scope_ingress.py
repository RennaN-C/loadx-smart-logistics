"""Persist ownership of external command receipts and registration imports."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0058"
down_revision = "20261129_0057"
branch_labels = None
depends_on = None

LEGACY = "00000000-0000-4000-8000-000000000301"
COMMANDS = "external_commands"
IMPORTS = "registration_imports"
SCOPES = (
    (
        COMMANDS,
        "user_id",
        ("integration_id", "event_hash"),
        "uq_external_commands__integration_id_event_hash",
    ),
    (
        IMPORTS,
        "recorded_by",
        ("recorded_by", "event_id"),
        "uq_registration_imports__recorded_by_event_id",
    ),
)


def _lock_ingress() -> None:
    op.execute(
        sa.text(
            "LOCK TABLE external_commands, registration_imports IN ACCESS EXCLUSIVE MODE"
        )
    )


def _add_record_validation() -> None:
    op.execute(
        sa.text(r"""
        CREATE FUNCTION loadx_g11_import_records_match(entity text, records jsonb, owner uuid)
        RETURNS boolean LANGUAGE plpgsql AS $$
        DECLARE
            record_json jsonb;
            record_id uuid;
        BEGIN
            IF jsonb_typeof(records) <> 'array' THEN
                RETURN false;
            END IF;
            FOR record_json IN SELECT value FROM jsonb_array_elements(records) LOOP
                IF COALESCE(record_json ->> 'id', '') !~
                   '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$' THEN
                    RETURN false;
                END IF;
                record_id := (record_json ->> 'id')::uuid;
                CASE entity
                    WHEN 'customers' THEN
                        PERFORM 1 FROM customers WHERE id = record_id AND organization_id = owner FOR KEY SHARE;
                    WHEN 'products' THEN
                        PERFORM 1 FROM products WHERE id = record_id AND organization_id = owner FOR KEY SHARE;
                    WHEN 'trucks' THEN
                        PERFORM 1 FROM trucks WHERE id = record_id AND organization_id = owner FOR KEY SHARE;
                    WHEN 'drivers' THEN
                        PERFORM 1 FROM drivers WHERE id = record_id AND organization_id = owner FOR KEY SHARE;
                    ELSE RETURN false;
                END CASE;
                IF NOT FOUND THEN
                    RETURN false;
                END IF;
            END LOOP;
            RETURN true;
        END;
        $$;
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION loadx_g11_enforce_import_records()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT loadx_g11_import_records_match(NEW.entity_type, NEW.records, NEW.organization_id) THEN
                RAISE EXCEPTION 'G11 registration import result ownership cannot be proven'
                    USING ERRCODE = '23514', CONSTRAINT = 'ck_registration_imports__organization_records';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    )


def upgrade() -> None:
    _lock_ingress()
    _add_record_validation()
    op.execute(
        sa.text(f"""
        DO $loadx_g11$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM external_commands AS command
                WHERE NOT EXISTS (
                    SELECT 1 FROM organization_memberships AS member
                    WHERE member.organization_id = '{LEGACY}' AND member.user_id = command.user_id
                )
            ) OR EXISTS (
                SELECT 1 FROM registration_imports AS imports
                WHERE NOT EXISTS (
                    SELECT 1 FROM organization_memberships AS member
                    WHERE member.organization_id = '{LEGACY}' AND member.user_id = imports.recorded_by
                ) OR NOT loadx_g11_import_records_match(imports.entity_type, imports.records, '{LEGACY}')
            ) THEN
                RAISE EXCEPTION 'G11 historical ingress ownership cannot be proven';
            END IF;
        END
        $loadx_g11$;
    """)
    )
    for table, actor, identity, legacy_unique in SCOPES:
        op.add_column(table, sa.Column("organization_id", sa.Uuid()))
        op.execute(sa.text(f"UPDATE {table} SET organization_id = '{LEGACY}'"))
        op.alter_column(table, "organization_id", nullable=False)
        op.drop_constraint(legacy_unique, table, type_="unique")
        op.create_unique_constraint(
            f"uq_{table}__organization_event", table, ["organization_id", *identity]
        )
        op.create_foreign_key(
            f"fk_{table}__organizations",
            table,
            "organizations",
            ["organization_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            f"fk_{table}__organization_actor",
            table,
            "organization_memberships",
            ["organization_id", actor],
            ["organization_id", "user_id"],
            ondelete="RESTRICT",
        )
    op.create_index(
        "ix_external_commands__organization_actor",
        COMMANDS,
        ["organization_id", "user_id"],
    )
    op.drop_index("ix_registration_imports__entity_recorded", table_name=IMPORTS)
    op.create_index(
        "ix_registration_imports__entity_recorded",
        IMPORTS,
        ["organization_id", "entity_type", "recorded_at", "id"],
    )
    op.create_index(
        "ix_registration_imports__organization_recorded",
        IMPORTS,
        ["organization_id", "recorded_at", "id"],
    )
    op.execute(
        sa.text("""
        CREATE TRIGGER registration_imports_organization_records
        BEFORE INSERT OR UPDATE OF organization_id, entity_type, records ON registration_imports
        FOR EACH ROW EXECUTE FUNCTION loadx_g11_enforce_import_records();
    """)
    )


def downgrade() -> None:
    _lock_ingress()
    op.execute(
        sa.text(f"""
        DO $loadx_g11$
        BEGIN
            IF EXISTS (SELECT 1 FROM external_commands WHERE organization_id <> '{LEGACY}')
               OR EXISTS (SELECT 1 FROM registration_imports WHERE organization_id <> '{LEGACY}') THEN
                RAISE EXCEPTION 'G11 nonlegacy ingress prevents downgrade';
            END IF;
        END
        $loadx_g11$;
    """)
    )
    op.execute(
        sa.text(
            "DROP TRIGGER registration_imports_organization_records ON registration_imports"
        )
    )
    op.execute(sa.text("DROP FUNCTION loadx_g11_enforce_import_records()"))
    op.execute(
        sa.text("DROP FUNCTION loadx_g11_import_records_match(text, jsonb, uuid)")
    )
    op.drop_index("ix_external_commands__organization_actor", table_name=COMMANDS)
    op.drop_index("ix_registration_imports__organization_recorded", table_name=IMPORTS)
    op.drop_index("ix_registration_imports__entity_recorded", table_name=IMPORTS)
    op.create_index(
        "ix_registration_imports__entity_recorded",
        IMPORTS,
        ["entity_type", "recorded_at", "id"],
    )
    for table, _actor, identity, legacy_unique in reversed(SCOPES):
        op.drop_constraint(f"fk_{table}__organization_actor", table, type_="foreignkey")
        op.drop_constraint(f"fk_{table}__organizations", table, type_="foreignkey")
        op.drop_constraint(f"uq_{table}__organization_event", table, type_="unique")
        op.create_unique_constraint(legacy_unique, table, list(identity))
        op.drop_column(table, "organization_id")
