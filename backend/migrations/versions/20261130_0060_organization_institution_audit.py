"""Snapshot contextual session authority and validate institutional audit ownership."""

import sqlalchemy as sa
from alembic import op

revision = "20261130_0060"
down_revision = "20261129_0059"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "auth_sessions",
        sa.Column("authorization_organization_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "auth_sessions", sa.Column("authorization_role", sa.String(32), nullable=True)
    )
    op.add_column(
        "auth_sessions", sa.Column("authorization_profile_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "auth_sessions", sa.Column("authorization_driver_id", sa.Uuid(), nullable=True)
    )
    op.execute("""UPDATE auth_sessions AS s SET authorization_organization_id=m.organization_id, authorization_role=m.role,
        authorization_profile_id=m.custom_profile_id, authorization_driver_id=m.driver_id
        FROM organization_memberships AS m
        WHERE s.active_organization_id=m.organization_id AND s.user_id=m.user_id""")
    # Preserve every 0059 entity check. Only the institutional source changes:
    # organization B owns its organization row, never the legacy singleton.
    op.execute(
        "ALTER FUNCTION loadx_audit_entity_matches(text, uuid, uuid) RENAME TO loadx_audit_entity_matches_0059"
    )
    op.execute("""
        CREATE FUNCTION loadx_audit_entity_matches(kind text, entity uuid, owner uuid)
        RETURNS boolean LANGUAGE plpgsql AS $$
        BEGIN
            IF kind = 'COMPANY_PROFILE' AND entity = owner THEN
                RETURN EXISTS (SELECT 1 FROM organizations WHERE id = owner);
            END IF;
            RETURN loadx_audit_entity_matches_0059(kind, entity, owner);
        END $$;
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM audit_events
                WHERE entity_type = 'COMPANY_PROFILE' AND entity_id = organization_id
                AND NOT loadx_audit_entity_matches_0059(entity_type, entity_id, organization_id)) THEN
                RAISE EXCEPTION 'organization institutional audit prevents downgrade';
            END IF;
        END $$;
    """)
    op.drop_column("auth_sessions", "authorization_driver_id")
    op.drop_column("auth_sessions", "authorization_profile_id")
    op.drop_column("auth_sessions", "authorization_role")
    op.drop_column("auth_sessions", "authorization_organization_id")
    op.execute("DROP FUNCTION loadx_audit_entity_matches(text, uuid, uuid)")
    op.execute(
        "ALTER FUNCTION loadx_audit_entity_matches_0059(text, uuid, uuid) RENAME TO loadx_audit_entity_matches"
    )
