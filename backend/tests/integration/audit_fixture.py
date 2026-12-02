"""Owner-only teardown for committed rows in the isolated integration database."""

from sqlalchemy import text


def execute_audit_fixture_cleanup(db, statement):
    from tests.integration.conftest import _required_test_database_url

    _required_test_database_url()
    db.execute(text("LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE"))
    protected = db.scalar(
        text("""
        SELECT EXISTS (SELECT 1 FROM pg_trigger
            WHERE tgrelid = 'audit_events'::regclass
              AND tgname = 'organization_audit_immutable')
    """)
    )
    if protected:
        db.execute(
            text(
                "ALTER TABLE audit_events DISABLE TRIGGER organization_audit_immutable"
            )
        )
    db.execute(statement)
    if protected:
        db.execute(
            text("ALTER TABLE audit_events ENABLE TRIGGER organization_audit_immutable")
        )
