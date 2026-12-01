"""Prove persistent polymorphic history ownership in PostgreSQL."""

import uuid
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.status_history.models import StatusHistory
from app.modules.status_history.repository import StatusHistoryRepository
from tests.integration.test_deliveries_api import seed_operational_scenario
from tests.integration.test_tenancy_g07a import loading_pair, trip_pair

__all__ = ("loading_pair", "trip_pair")
MIGRATION = import_module("migrations.versions.20261129_0054_scope_status_history")


def test_polymorphic_history_rejects_cross_scope_and_hides_known_ids(
    trip_pair, session_factory
):
    _, local, foreign = trip_pair
    with session_factory() as db:
        a = StatusHistoryRepository(db)
        b = StatusHistoryRepository(db, foreign["organization"])
        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            a.add(
                StatusHistory(
                    entity_type="TRIP",
                    entity_id=foreign["trip"],
                    new_status="SCHEDULED",
                )
            )
        assert (
            rejected.value.orig.diag.constraint_name
            == "fk_status_history__organization_source"
        )

        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            b.add(
                StatusHistory(
                    entity_type="ORDER", entity_id=uuid.uuid4(), new_status="CREATED"
                )
            )
        assert (
            rejected.value.orig.diag.constraint_name
            == "fk_status_history__organization_source"
        )

        event = b.add(
            StatusHistory(
                entity_type="TRIP", entity_id=foreign["trip"], new_status="SCHEDULED"
            )
        )
        assert b.get(event.id) is event
        assert a.get(event.id) is None
        assert not a.list("TRIP", foreign["trip"])
        assert a.list("TRIP", uuid.UUID(local["id"]))
        with (
            pytest.raises(DBAPIError, match="History downgrade refused"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            import_module(
                "migrations.versions.20261201_0062_organization_audit_append_only"
            ).downgrade()
            import_module(
                "migrations.versions.20261130_0061_platform_administration"
            ).downgrade()
            import_module(
                "migrations.versions.20261130_0060_organization_institution_audit"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0059_scope_audit_events"
            ).downgrade()
            import_module("migrations.versions.20261129_0058_scope_ingress").downgrade()
            import_module(
                "migrations.versions.20261129_0057_scope_notification_preferences"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0056_scope_notifications"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0055_scope_delivery_evidences"
            ).downgrade()
            MIGRATION.downgrade()


def test_legacy_history_round_trip_keeps_unattributed_event(session_factory):
    scenario = seed_operational_scenario(session_factory)
    with session_factory() as db:
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        event = StatusHistoryRepository(db).add(
            StatusHistory(
                entity_type="ORDER",
                entity_id=scenario.order_ids[0],
                new_status="PLANNED",
            )
        )
        query = text(
            "SELECT entity_id, entity_type, old_status, new_status, changed_by, created_at FROM status_history WHERE id=:id"
        )
        values = {"id": event.id}
        before = db.execute(query, values).one()
        with Operations.context(MigrationContext.configure(db.connection())):
            import_module(
                "migrations.versions.20261201_0062_organization_audit_append_only"
            ).downgrade()
            import_module(
                "migrations.versions.20261130_0061_platform_administration"
            ).downgrade()
            import_module(
                "migrations.versions.20261130_0060_organization_institution_audit"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0059_scope_audit_events"
            ).downgrade()
            import_module("migrations.versions.20261129_0058_scope_ingress").downgrade()
            import_module(
                "migrations.versions.20261129_0057_scope_notification_preferences"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0056_scope_notifications"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0055_scope_delivery_evidences"
            ).downgrade()
            MIGRATION.downgrade()
            MIGRATION.upgrade()
            import_module(
                "migrations.versions.20261129_0055_scope_delivery_evidences"
            ).upgrade()
            import_module(
                "migrations.versions.20261129_0056_scope_notifications"
            ).upgrade()
            import_module(
                "migrations.versions.20261129_0057_scope_notification_preferences"
            ).upgrade()
            import_module("migrations.versions.20261129_0058_scope_ingress").upgrade()
            import_module(
                "migrations.versions.20261129_0059_scope_audit_events"
            ).upgrade()
            import_module(
                "migrations.versions.20261130_0060_organization_institution_audit"
            ).upgrade()
            import_module(
                "migrations.versions.20261130_0061_platform_administration"
            ).upgrade()
            import_module(
                "migrations.versions.20261201_0062_organization_audit_append_only"
            ).upgrade()
        assert db.execute(query, values).one() == before
        db.refresh(event)
        assert event.organization_id == LEGACY_ORGANIZATION_ID
        assert event.changed_by is None
