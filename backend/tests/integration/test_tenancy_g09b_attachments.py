"""Attachment metadata, membership and storage key isolation on PostgreSQL 16."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.modules.attachments.models import OperationalAttachment
from app.modules.attachments.repository import AttachmentRepository
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.users.models import User
from tests.integration.test_tenancy_g07a import loading_pair, trip_pair

__all__ = ("loading_pair", "trip_pair")


def test_same_actor_event_in_two_organizations_keeps_attachments_separate(
    client, trip_pair, session_factory
):
    scenario, local, other = trip_pair
    local_trip = uuid.UUID(local["id"])
    event = uuid.uuid4()
    with session_factory() as db:
        actor = db.scalar(select(User.id).where(User.name == "Gestor Operacional"))
        db.add(
            OrganizationMembership(
                organization_id=other["organization"],
                user_id=actor,
                role="LOGISTICS_MANAGER",
                status="ACTIVE",
            )
        )
        db.flush()

        def candidate(organization_id, trip_id, *, legacy_key=False):
            identifier = uuid.uuid4()
            return OperationalAttachment(
                id=identifier,
                storage_key=identifier
                if legacy_key
                else uuid.uuid5(organization_id, f"loadx:attachment:{identifier}"),
                trip_id=trip_id,
                recorded_by=actor,
                event_id=event,
                media_type="image/png",
                size_bytes=5,
                sha256="a" * 64,
                fingerprint="b" * 64,
            )

        a = AttachmentRepository(db, LEGACY_ORGANIZATION_ID)
        b = AttachmentRepository(db, other["organization"])
        first, inserted = a.claim(candidate(LEGACY_ORGANIZATION_ID, local_trip))
        assert inserted
        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            b.claim(candidate(other["organization"], local_trip))
        assert (
            rejected.value.orig.diag.constraint_name
            == "fk_operational_attachments__org_trip_id"
        )
        with pytest.raises(IntegrityError) as rejected, db.begin_nested():
            b.claim(candidate(other["organization"], other["trip"], legacy_key=True))
        assert (
            rejected.value.orig.diag.constraint_name
            == "ck_operational_attachments__legacy_storage_key"
        )
        foreign, inserted = b.claim(candidate(other["organization"], other["trip"]))
        assert inserted
        assert first.id != foreign.id and first.storage_key != foreign.storage_key
        assert b.get("trips", other["trip"], foreign.id) is foreign
        assert a.get("trips", other["trip"], foreign.id) is None
        foreign_id = foreign.id
        db.commit()

    headers = {
        **scenario.manager_headers,
        "X-Organization-ID": str(other["organization"]),
    }
    resource = f"/api/v1/attachments/trips/{other['trip']}/{foreign_id}"
    result = client.get(resource, headers=headers)
    assert result.status_code == 404
    assert result.json()["code"] == "ATTACHMENT_RESOURCE_NOT_FOUND"
