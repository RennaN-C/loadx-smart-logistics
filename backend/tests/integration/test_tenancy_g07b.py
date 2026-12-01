"""Integration proof for persistent delivery ownership and legacy cutover."""

import uuid
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.modules.deliveries.repository import TripRepository
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from tests.integration.test_deliveries_api import create_trip, seed_operational_scenario
from tests.integration.test_tenancy_g07a import loading_pair, trip_pair

__all__ = ("loading_pair", "trip_pair")
MIGRATION = "migrations.versions.20261128_0050_scope_deliveries"


def test_delivery_list_scopes_totals_and_known_ids(client, trip_pair, session_factory):
    scenario, local, foreign = trip_pair
    with session_factory() as db:
        foreign_delivery = TripRepository(db, foreign["organization"]).get_delivery(
            foreign["delivery"]
        )
        assert foreign_delivery.organization_id == foreign["organization"]
        assert TripRepository(db).get_delivery(foreign_delivery.id) is None
    response = client.get(
        "/api/v1/deliveries",
        headers={
            **scenario.manager_headers,
            "X-Organization-ID": str(foreign["organization"]),
        },
        params={"status": "PENDING", "page_size": 1, "sort_order": "asc"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == len(local["deliveries"])
    assert [item["id"] for item in response.json()["items"]] == [
        min(delivery["id"] for delivery in local["deliveries"])
    ]


def test_sql_and_downgrade_reject_crossed_or_foreign_rows(trip_pair, session_factory):
    _, local, foreign = trip_pair
    key = uuid.UUID(local["deliveries"][0]["id"])
    with session_factory() as db:
        parents = inspect(db.connection()).get_foreign_keys("deliveries")
        assert {
            constraint["referred_table"]
            for constraint in parents
            if constraint["constrained_columns"][0] == "organization_id"
        } == {"organizations", "trips", "orders", "load_distribution_parts"}
        with pytest.raises(IntegrityError) as error, db.begin_nested():
            db.execute(
                text("UPDATE deliveries SET organization_id=:org WHERE id=:id"),
                {"org": foreign["organization"], "id": key},
            )
        assert error.value.orig.sqlstate == "23503"
        with (
            pytest.raises(DBAPIError, match="G07-B downgrade refused"),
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
            import_module(
                "migrations.versions.20261129_0054_scope_status_history"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0053_scope_operational_attachments"
            ).downgrade()
            import_module(
                "migrations.versions.20261128_0052_scope_occurrences"
            ).downgrade()
            import_module(
                "migrations.versions.20261128_0051_scope_delivery_trip_events"
            ).downgrade()
            import_module(MIGRATION).downgrade()
        assert (
            TripRepository(db).get_delivery(key).organization_id
            == LEGACY_ORGANIZATION_ID
        )


def test_legacy_delivery_round_trip_preserves_rows_without_default(
    client, session_factory
):
    scenario = seed_operational_scenario(session_factory)
    create_trip(client, scenario)
    with session_factory() as db:
        rows = text(
            "SELECT id,trip_id,order_id,distribution_part_id,status,sequence,delivered_at FROM deliveries ORDER BY id"
        )
        before = db.execute(rows).all()
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        with Operations.context(MigrationContext.configure(db.connection())):
            migration = import_module(MIGRATION)
            events = import_module(
                "migrations.versions.20261128_0051_scope_delivery_trip_events"
            )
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
            import_module(
                "migrations.versions.20261129_0054_scope_status_history"
            ).downgrade()
            import_module(
                "migrations.versions.20261129_0053_scope_operational_attachments"
            ).downgrade()
            import_module(
                "migrations.versions.20261128_0052_scope_occurrences"
            ).downgrade()
            events.downgrade()
            migration.downgrade()
            assert db.execute(rows).all() == before
            migration.upgrade()
            events.upgrade()
            import_module(
                "migrations.versions.20261128_0052_scope_occurrences"
            ).upgrade()
            import_module(
                "migrations.versions.20261129_0053_scope_operational_attachments"
            ).upgrade()
            import_module(
                "migrations.versions.20261129_0054_scope_status_history"
            ).upgrade()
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
        assert db.execute(rows).all() == before
        column = next(
            col
            for col in inspect(db.connection()).get_columns("deliveries")
            if col["name"] == "organization_id"
        )
        assert column["nullable"] is False
        assert column["default"] is None
