"""G07-B PostgreSQL 16 verification for persistent trip event history."""

import uuid
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.modules.deliveries.cancellation_service import TripCancellation
from app.modules.deliveries.exception_models import DeliveryException
from app.modules.deliveries.interruption_service import TripInterruptionEvent
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.users.models import User
from tests.integration.test_deliveries_api import create_trip, seed_operational_scenario
from tests.integration.test_tenancy_g07a import loading_pair, trip_pair

__all__ = ("loading_pair", "trip_pair")
MIGRATION = "migrations.versions.20261128_0051_scope_delivery_trip_events"


def _actor(db):
    return db.scalar(select(User.id).where(User.name == "Gestor Operacional"))


@pytest.mark.parametrize(
    ("event_type", "extra_fields"),
    [(TripInterruptionEvent, {"action": "INTERRUPTED"}), (TripCancellation, {})],
)
def test_request_keys_are_isolated_and_require_contextual_actor(
    trip_pair, session_factory, event_type, extra_fields
):
    _, local, other = trip_pair
    event_key = uuid.uuid4()
    with session_factory() as db:
        actor_id = _actor(db)
        common = {
            "actor_id": actor_id,
            "idempotency_key": event_key,
            "reason": "Motivo para teste sintético",
            **extra_fields,
        }
        db.add(
            event_type(
                organization_id=LEGACY_ORGANIZATION_ID,
                trip_id=uuid.UUID(local["id"]),
                **common,
            )
        )
        db.flush()
        with pytest.raises(IntegrityError) as denied, db.begin_nested():
            db.add(
                event_type(
                    organization_id=other["organization"],
                    trip_id=other["trip"],
                    **common,
                )
            )
            db.flush()
        assert (
            denied.value.orig.diag.constraint_name
            == f"fk_{event_type.__tablename__}__organization_actor"
        )
        db.add(
            OrganizationMembership(
                organization_id=other["organization"],
                user_id=actor_id,
                role="LOGISTICS_MANAGER",
                status="ACTIVE",
            )
        )
        db.flush()
        db.add(
            event_type(
                organization_id=other["organization"], trip_id=other["trip"], **common
            )
        )
        db.flush()
        assert set(
            db.scalars(
                select(event_type.organization_id).where(
                    event_type.idempotency_key == event_key
                )
            )
        ) == {LEGACY_ORGANIZATION_ID, other["organization"]}
        with (
            pytest.raises(DBAPIError, match="event downgrade refused"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            import_module(MIGRATION).downgrade()
        assert (
            len(
                db.scalars(
                    select(event_type.id).where(event_type.idempotency_key == event_key)
                ).all()
            )
            == 2
        )


def test_exception_requires_exact_delivery_and_preserves_legacy_history(
    client, session_factory
):
    first_scenario = seed_operational_scenario(session_factory)
    second_scenario = seed_operational_scenario(session_factory)
    first = create_trip(client, first_scenario)
    second = create_trip(client, second_scenario)
    migration = import_module(MIGRATION)
    with session_factory() as db:
        parameters = {
            "id": uuid.uuid4(),
            "delivery": uuid.UUID(first["deliveries"][0]["id"]),
            "trip": uuid.UUID(second["id"]),
            "actor": _actor(db),
            "key": uuid.uuid4(),
            "org": LEGACY_ORGANIZATION_ID,
        }
        with pytest.raises(IntegrityError) as denied, db.begin_nested():
            db.execute(
                text("""
                INSERT INTO delivery_exceptions (id, organization_id, delivery_id, trip_id, actor_id, idempotency_key, code, reason)
                VALUES (:id, :org, :delivery, :trip, :actor, :key, 'REFUSED', 'Histórico fictício')
            """),
                parameters,
            )
        assert (
            denied.value.orig.diag.constraint_name
            == "fk_delivery_exceptions__organization_delivery"
        )
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        with Operations.context(MigrationContext.configure(db.connection())):
            attachment_scope = import_module(
                "migrations.versions.20261129_0053_scope_operational_attachments"
            )
            occurrence_scope = import_module(
                "migrations.versions.20261128_0052_scope_occurrences"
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
            attachment_scope.downgrade()
            occurrence_scope.downgrade()
            migration.downgrade()
            parameters["trip"] = uuid.UUID(first["id"])
            db.execute(
                text("""
                INSERT INTO delivery_exceptions (id, delivery_id, trip_id, actor_id, idempotency_key, code, reason)
                VALUES (:id, :delivery, :trip, :actor, :key, 'REFUSED', 'Histórico fictício')
            """),
                parameters,
            )
            before = db.execute(
                text(
                    "SELECT id, delivery_id, trip_id, actor_id, idempotency_key, code, reason, created_at FROM delivery_exceptions"
                )
            ).one()
            migration.upgrade()
            occurrence_scope.upgrade()
            attachment_scope.upgrade()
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
        event = db.scalar(select(DeliveryException))
        assert (
            event.id,
            event.delivery_id,
            event.trip_id,
            event.actor_id,
            event.idempotency_key,
            event.code,
            event.reason,
            event.created_at,
        ) == tuple(before)
        assert event.organization_id == LEGACY_ORGANIZATION_ID
