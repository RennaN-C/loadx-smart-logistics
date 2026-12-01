"""A/B ownership and HTTP containment for notification and outbox rows."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.pagination import PaginationParams
from app.modules.notifications.models import (
    NotificationRecipient,
    OperationalNotification,
)
from app.modules.notifications.outbox_models import OutboxEvent
from app.modules.notifications.outbox_repository import OutboxRepository
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.users.models import User
from tests.integration.test_tenancy_g06b import loading_pair
from tests.integration.test_tenancy_g07a import trip_pair
from tests.integration.test_tenancy_g08a_occurrence_reads import occurrence_pair

__all__ = ("loading_pair", "occurrence_pair", "trip_pair")


def test_foreign_notification_and_outbox_are_hidden_from_legacy_session(
    occurrence_pair, client, session_factory
):
    scenario, _, foreign, (_, foreign_occurrence_id) = occurrence_pair
    with session_factory() as db:
        manager = db.scalar(select(User).where(User.role == "LOGISTICS_MANAGER"))
        admin = db.scalar(select(User).where(User.role == "ADMIN"))
        manager_id, admin_id = manager.id, admin.id
        db.add(
            OrganizationMembership(
                organization_id=foreign["organization"],
                user_id=manager_id,
                role="CHECKER",
                status="ACTIVE",
            )
        )
        notification = OperationalNotification(
            organization_id=foreign["organization"],
            event_type="OCCURRENCE_REGISTERED",
            occurrence_id=foreign_occurrence_id,
            trip_id=foreign["trip"],
            recipient_driver_id=foreign["driver"],
            correlation_id=uuid.uuid4(),
        )
        db.add(notification)
        db.flush()
        db.add(
            NotificationRecipient(
                organization_id=foreign["organization"],
                notification_id=notification.id,
                user_id=manager_id,
            )
        )
        event = OutboxEvent(
            organization_id=foreign["organization"],
            notification_id=notification.id,
            event_type=notification.event_type,
            correlation_id=notification.correlation_id,
            idempotency_key=f"notification:{notification.id}:WHATSAPP_MOCK:v1",
        )
        db.add(event)
        db.commit()
        notification_id, event_id = notification.id, event.id

    with session_factory() as db:
        repository = OutboxRepository(db, organization_id=LEGACY_ORGANIZATION_ID)
        assert repository.get(event_id) is None
        assert (
            repository.list(
                PaginationParams(1, 10, "desc"), status=None, event_type=None
            ).total
            == 0
        )
        with pytest.raises(IntegrityError):
            db.add(
                NotificationRecipient(
                    organization_id=LEGACY_ORGANIZATION_ID,
                    notification_id=notification_id,
                    user_id=admin_id,
                )
            )
            db.flush()

    with session_factory() as db:
        db.add(
            OperationalNotification(
                organization_id=LEGACY_ORGANIZATION_ID,
                event_type="OCCURRENCE_REGISTERED",
                occurrence_id=foreign_occurrence_id,
                trip_id=foreign["trip"],
                recipient_driver_id=foreign["driver"],
                correlation_id=uuid.uuid4(),
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()

    inbox = client.get("/api/v1/notifications", headers=scenario.manager_headers)
    assert inbox.status_code == 200, inbox.text
    assert inbox.json()["total"] == 0
    detail = client.get(
        f"/api/v1/outbox-events/{event_id}", headers=scenario.admin_headers
    )
    assert detail.status_code == 403
    assert detail.json()["code"] == "PLATFORM_CONSOLE_REQUIRED"
    assert str(notification_id) not in detail.text
