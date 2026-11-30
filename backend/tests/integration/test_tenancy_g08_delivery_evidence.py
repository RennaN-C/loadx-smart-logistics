"""Database-level isolation for receipt evidence across synthetic organizations."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.modules.deliveries.evidence_models import DeliveryEvidence
from app.modules.deliveries.evidence_repository import DeliveryEvidenceRepository
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.status_history.models import StatusHistory
from app.modules.status_history.repository import StatusHistoryRepository
from app.modules.users.models import User
from tests.integration.test_tenancy_g07a import loading_pair, trip_pair

__all__ = ("loading_pair", "trip_pair")


def test_scoped_receipt_and_event_identity_are_enforced(trip_pair, session_factory):
    _, local, foreign = trip_pair
    local_delivery = uuid.UUID(local["deliveries"][0]["id"])
    other = foreign["organization"]
    key = uuid.uuid4()

    with session_factory() as db:
        actor = db.scalar(select(User.id).where(User.name == "Gestor Operacional"))
        local_receipt = StatusHistoryRepository(db).add(
            StatusHistory(
                entity_type="DELIVERY", entity_id=local_delivery, new_status="DELIVERED"
            )
        )
        foreign_receipt = StatusHistoryRepository(db, other).add(
            StatusHistory(
                entity_type="DELIVERY",
                entity_id=foreign["delivery"],
                new_status="DELIVERED",
            )
        )

        def candidate(organization_id, delivery_id, receipt_id):
            identifier = uuid.uuid4()
            return DeliveryEvidence(
                id=identifier,
                storage_key=uuid.uuid5(organization_id, f"loadx:evidence:{identifier}"),
                delivery_id=delivery_id,
                receipt_id=receipt_id,
                recorded_by=actor,
                event_id=key,
                kind="PHOTO",
                media_type="image/png",
                size_bytes=5,
                sha256="a" * 64,
                fingerprint="b" * 64,
            )

        local_repository = DeliveryEvidenceRepository(db, LEGACY_ORGANIZATION_ID)
        foreign_repository = DeliveryEvidenceRepository(db, other)
        first, inserted = local_repository.claim(
            candidate(LEGACY_ORGANIZATION_ID, local_delivery, local_receipt.id)
        )
        assert inserted
        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            foreign_repository.claim(
                candidate(other, foreign["delivery"], local_receipt.id)
            )
        assert (
            rejected.value.orig.diag.constraint_name
            == "fk_delivery_evidences__exact_receipt"
        )
        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            foreign_repository.claim(
                candidate(other, foreign["delivery"], foreign_receipt.id)
            )
        assert (
            rejected.value.orig.diag.constraint_name
            == "fk_delivery_evidences__org_author"
        )
        db.add(
            OrganizationMembership(
                organization_id=other,
                user_id=actor,
                role="LOGISTICS_MANAGER",
                status="ACTIVE",
            )
        )
        db.flush()
        second, inserted = foreign_repository.claim(
            candidate(other, foreign["delivery"], foreign_receipt.id)
        )
        assert inserted and second.storage_key != first.storage_key
        assert foreign_repository.get(foreign["delivery"], second.id) is second
        assert local_repository.get(foreign["delivery"], second.id) is None
        assert not local_repository.exists(second.id)
