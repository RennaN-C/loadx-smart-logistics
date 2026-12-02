"""Shared audit migration sequence for isolated PostgreSQL integration tests.

Callers retain their existing Alembic Operations context and transaction.
"""

from importlib import import_module

_AUDIT_REVISIONS = (
    "migrations.versions.20261129_0059_scope_audit_events",
    "migrations.versions.20261130_0060_organization_institution_audit",
    "migrations.versions.20261130_0061_platform_administration",
    "migrations.versions.20261201_0062_organization_audit_append_only",
)


def downgrade_audit_revisions() -> None:
    for revision in reversed(_AUDIT_REVISIONS):
        import_module(revision).downgrade()


def upgrade_audit_revisions() -> None:
    for revision in _AUDIT_REVISIONS:
        import_module(revision).upgrade()
