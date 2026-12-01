"""G07-A PostgreSQL 16 trip ownership, indirect delivery reads and safe backfill."""

import uuid
from datetime import UTC, datetime, timedelta
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.pagination import PaginationParams
from app.database.tenancy import bind_organization
from app.modules.deliveries.models import Delivery, Trip
from app.modules.deliveries.reference_service import DeliveryReferenceService
from app.modules.deliveries.repository import TripRepository
from app.modules.deliveries.service import TripNotFoundError, TripService
from app.modules.drivers.models import Driver
from app.modules.load_planning.models import LoadPlanOrder
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.reports.assistant_repository import AssistantMetricsRepository
from app.modules.users.models import User
from tests.integration.test_deliveries_api import create_trip, seed_operational_scenario
from tests.integration.test_tenancy_g06b import loading_pair

__all__ = ("loading_pair",)
MIGRATION = "migrations.versions.20261126_0049_scope_trips"
DELIVERY_MIGRATION = "migrations.versions.20261128_0050_scope_deliveries"


def _foreign_driver(db, organization_id):
    driver = Driver(
        organization_id=organization_id,
        name="Motorista sintético G07-A",
        document="G07A-" + uuid.uuid4().hex[:12],
        phone="11900000000",
        license_number=uuid.uuid4().hex[:11],
        license_category="D",
        active=True,
    )
    db.add(driver)
    db.flush()
    return driver


@pytest.fixture
def trip_pair(client, session_factory, loading_pair):
    scenario, _, foreign = loading_pair
    local = create_trip(client, scenario)
    with session_factory() as db:
        driver = _foreign_driver(db, foreign["organization"])
        order_id = db.scalar(
            select(LoadPlanOrder.order_id).where(
                LoadPlanOrder.load_plan_id == foreign["plan"]
            )
        )
        trip = Trip(
            organization_id=foreign["organization"],
            load_plan_id=foreign["plan"],
            driver_id=driver.id,
            deliveries=[Delivery(order_id=order_id, sequence=1, status="PENDING")],
        )
        TripRepository(db, foreign["organization"]).add(trip)
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        foreign = {
            **foreign,
            "trip": trip.id,
            "driver": driver.id,
            "delivery": trip.deliveries[0].id,
            "order": order_id,
        }
        db.commit()
    return scenario, local, foreign


def test_trip_and_delivery_repositories_ignore_cached_foreign_ids(
    trip_pair, session_factory
):
    scenario, local, foreign = trip_pair
    with session_factory() as db:
        a = TripRepository(db)
        b = TripRepository(db, foreign["organization"])
        assert b.get(foreign["trip"]).organization_id == foreign["organization"]
        assert b.get_delivery(foreign["delivery"]).trip_id == foreign["trip"]
        assert a.get(foreign["trip"]) is None
        assert a.get_for_update(foreign["trip"]) is None
        assert a.get_by_load_plan_id(foreign["plan"]) is None
        assert a.get_delivery(foreign["delivery"]) is None
        assert a.get_delivery_for_update(foreign["delivery"]) is None
        assert a.list_deliveries_for_update(foreign["trip"]) == []
        assert a.list_driver_trips(foreign["driver"], statuses=("SCHEDULED",)) == []
        assert db.scalars(a.ids_for_driver(foreign["driver"])).all() == []
        assert a.assigned_order_ids([foreign["order"]]) == frozenset()
        assert (
            a.list(PaginationParams(page=1, page_size=1, sort_order="desc")).total == 1
        )
        assert a.count_trips_by_status() == {"SCHEDULED": 1}
        assert sum(a.count_deliveries_by_status().values()) == len(local["deliveries"])
        assert a.get(uuid.UUID(local["id"])).driver_id == scenario.driver_id
        reference = DeliveryReferenceService(db)
        assert reference.get_trip_for_notification(foreign["trip"]) is None
        assert reference.get_trip_for_load_plan(foreign["plan"]) is None
        assert reference.get_delivery(foreign["delivery"]) is None
        assert reference.get_current_delivery(foreign["trip"]) is None
        projection = reference.plan_operation_projection()
        assert foreign["trip"] not in db.scalars(select(projection.c.trip_id)).all()


@pytest.mark.parametrize(
    "operation", ["trip", "trip_status", "delivery_status", "receipt", "pdf"]
)
def test_http_known_foreign_trip_and_delivery_ids_are_hidden(
    trip_pair, client, operation
):
    scenario, _, foreign = trip_pair
    headers = {
        **scenario.manager_headers,
        "X-Organization-ID": str(foreign["organization"]),
    }
    if operation == "trip":
        response = client.get(f"/api/v1/trips/{foreign['trip']}", headers=headers)
    elif operation == "trip_status":
        response = client.patch(
            f"/api/v1/trips/{foreign['trip']}/status",
            headers=headers,
            json={"status": "IN_ROUTE"},
        )
    elif operation == "delivery_status":
        response = client.patch(
            f"/api/v1/deliveries/{foreign['delivery']}/status",
            headers=headers,
            json={"status": "IN_DELIVERY"},
        )
    elif operation == "receipt":
        response = client.get(
            f"/api/v1/deliveries/{foreign['delivery']}/receipt", headers=headers
        )
    else:
        response = client.get(
            f"/api/v1/reports/trips/{foreign['trip']}", headers=headers
        )
    assert response.status_code == 404, response.text
    assert str(foreign["trip"]) not in response.text
    assert str(foreign["delivery"]) not in response.text


def test_trip_list_and_agenda_scope_before_pagination(trip_pair, client):
    scenario, local, foreign = trip_pair
    response = client.get(
        "/api/v1/trips",
        headers=scenario.manager_headers,
        params={"page_size": 1, "organization_id": str(foreign["organization"])},
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [item["id"] for item in response.json()["items"]] == [local["id"]]
    now = datetime.now(UTC)
    response = client.get(
        "/api/v1/operations/agenda",
        headers=scenario.admin_headers,
        params={
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "kind": "TRIP_CREATED",
        },
    )
    assert response.status_code == 200, response.text
    assert [item["resource_id"] for item in response.json()["items"]] == [local["id"]]


@pytest.mark.parametrize("column", ["driver_id", "organization_id"])
def test_database_rejects_crossed_trip_parents(trip_pair, session_factory, column):
    _, local, foreign = trip_pair
    value = foreign["driver"] if column == "driver_id" else foreign["organization"]
    with session_factory() as db:
        with pytest.raises(IntegrityError) as error, db.begin_nested():
            db.execute(
                update(Trip)
                .where(Trip.id == uuid.UUID(local["id"]))
                .values(**{column: value})
            )
        assert error.value.orig.sqlstate == "23503"
        assert (
            TripRepository(db).get(uuid.UUID(local["id"])).organization_id
            == LEGACY_ORGANIZATION_ID
        )


def test_contextual_service_reads_own_trip_and_blocks_forged_repository_write(
    trip_pair, session_factory
):
    _, local, foreign = trip_pair
    with session_factory() as db:
        with pytest.raises(ValueError, match="different organization"):
            TripRepository(db).add(
                Trip(
                    organization_id=foreign["organization"],
                    load_plan_id=foreign["plan"],
                    driver_id=foreign["driver"],
                )
            )
        bind_organization(db, foreign["organization"])
        service = TripService(db, organization_id=foreign["organization"])
        actor = User(role="ADMIN", active=True)
        assert (
            service.get_trip(foreign["trip"], current_user=actor).id == foreign["trip"]
        )
        with pytest.raises(TripNotFoundError):
            service.get_trip(uuid.UUID(local["id"]), current_user=actor)


def test_downgrade_preserves_foreign_trips_by_refusing_collapse(
    trip_pair, session_factory
):
    _, _, foreign = trip_pair
    with session_factory() as db:
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        with (
            pytest.raises(DBAPIError, match="G07-A downgrade refused"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            db.execute(
                text("DELETE FROM deliveries WHERE id=:id"), {"id": foreign["delivery"]}
            )
            db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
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
            import_module(DELIVERY_MIGRATION).downgrade()
            import_module(MIGRATION).downgrade()
        assert (
            TripRepository(db, foreign["organization"]).get(foreign["trip"]).driver_id
            == foreign["driver"]
        )
        column = next(
            column
            for column in inspect(db.connection()).get_columns("trips")
            if column["name"] == "organization_id"
        )
        assert not column["nullable"] and column["default"] is None


def test_round_trip_preserves_trip_and_delivery_identity_status_and_timestamps(
    client, session_factory
):
    scenario = seed_operational_scenario(session_factory)
    trip = create_trip(client, scenario)
    snapshot = text(
        "SELECT id,load_plan_id,driver_id,status,started_at,finished_at,created_at FROM trips ORDER BY id"
    )
    deliveries = text(
        "SELECT id,trip_id,order_id,distribution_part_id,status,sequence,delivered_at FROM deliveries ORDER BY id"
    )
    with session_factory() as db:
        before, before_deliveries = (
            db.execute(snapshot).all(),
            db.execute(deliveries).all(),
        )
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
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
            import_module(DELIVERY_MIGRATION).downgrade()
            import_module(MIGRATION).downgrade()
            assert db.execute(snapshot).all() == before
            import_module(MIGRATION).upgrade()
            import_module(DELIVERY_MIGRATION).upgrade()
            import_module(
                "migrations.versions.20261128_0051_scope_delivery_trip_events"
            ).upgrade()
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
        assert db.execute(snapshot).all() == before
        assert db.execute(deliveries).all() == before_deliveries
        assert (
            TripRepository(db).get(uuid.UUID(trip["id"])).organization_id
            == LEGACY_ORGANIZATION_ID
        )


def test_upgrade_rejects_crossed_legacy_trip_before_schema_changes(
    loading_pair, session_factory
):
    scenario, _, foreign = loading_pair
    with session_factory() as db:
        driver = _foreign_driver(db, foreign["organization"])
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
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
            import_module(DELIVERY_MIGRATION).downgrade()
            import_module(MIGRATION).downgrade()
        identifier = uuid.uuid4()
        db.execute(
            text(
                "INSERT INTO trips(id,load_plan_id,driver_id,status) VALUES (:id,:plan,:driver,'SCHEDULED')"
            ),
            {"id": identifier, "plan": scenario.load_plan_id, "driver": driver.id},
        )
        with (
            pytest.raises(DBAPIError, match="G07-A upgrade refused"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            import_module(MIGRATION).upgrade()
        assert (
            db.scalar(
                text("SELECT driver_id FROM trips WHERE id=:id"), {"id": identifier}
            )
            == driver.id
        )
        assert "organization_id" not in {
            column["name"] for column in inspect(db.connection()).get_columns("trips")
        }


def test_fleet_metrics_ignore_foreign_trip_even_when_it_has_started(
    trip_pair, session_factory
):
    _, _, foreign = trip_pair
    now = datetime.now(UTC)
    with session_factory() as db:
        trip = TripRepository(db, foreign["organization"]).get(foreign["trip"])
        trip.status, trip.started_at = "IN_ROUTE", now
        db.flush()
        result = AssistantMetricsRepository(db).fleet(
            now - timedelta(days=1), now + timedelta(days=1)
        )
        assert result["trips_started"] == 0
        assert result["distinct_trucks_used"] == 0
