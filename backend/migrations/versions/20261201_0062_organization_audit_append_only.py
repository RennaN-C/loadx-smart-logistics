"""Protect organization audit history without rewriting any historical row."""

from alembic import op

revision = "20261201_0062"
down_revision = "20261130_0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION loadx_organization_audit_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            RAISE EXCEPTION 'organization audit is append-only' USING ERRCODE = '55000';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER organization_audit_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION loadx_organization_audit_immutable()
    """)


def downgrade() -> None:
    # Only removes wiring added by this revision. Both sets of rows stay intact.
    op.execute("DROP TRIGGER organization_audit_immutable ON audit_events")
    op.execute("DROP FUNCTION loadx_organization_audit_immutable()")
