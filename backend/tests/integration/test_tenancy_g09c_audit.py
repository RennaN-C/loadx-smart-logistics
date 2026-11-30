"""Administrative audit rows must retain their organization and source ownership."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.pagination import PaginationParams
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    Organization,
    OrganizationMembership,
)
from app.modules.products.models import Product
from app.modules.status_history.models import AuditEvent
from app.modules.status_history.repository import StatusHistoryRepository
from app.modules.users.models import User


def test_audit_is_scoped_and_rejects_foreign_entity_and_actor(session_factory):
    with session_factory() as db:
        actor = User(
            name="Auditor ficticio",
            email=f"{uuid.uuid4()}@example.test",
            password_hash="unused",
            role="ADMIN",
            active=True,
        )
        other_actor = User(
            name="Outro auditor ficticio",
            email=f"{uuid.uuid4()}@example.test",
            password_hash="unused",
            role="ADMIN",
            active=True,
        )
        b = Organization(
            legal_name="Empresa B ficticia", display_name="Empresa B", status="ACTIVE"
        )
        db.add_all([actor, other_actor, b])
        db.flush()
        db.add_all(
            [
                OrganizationMembership(
                    organization_id=LEGACY_ORGANIZATION_ID,
                    user_id=actor.id,
                    role="ADMIN",
                ),
                OrganizationMembership(
                    organization_id=b.id, user_id=actor.id, role="ADMIN"
                ),
                OrganizationMembership(
                    organization_id=LEGACY_ORGANIZATION_ID,
                    user_id=other_actor.id,
                    role="ADMIN",
                ),
            ]
        )
        a_product = Product(
            organization_id=LEGACY_ORGANIZATION_ID,
            code=uuid.uuid4().hex,
            name="Produto A",
            width_cm=1,
            length_cm=1,
            height_cm=1,
            weight_kg=1,
        )
        b_product = Product(
            organization_id=b.id,
            code=uuid.uuid4().hex,
            name="Produto B",
            width_cm=1,
            length_cm=1,
            height_cm=1,
            weight_kg=1,
        )
        db.add_all([a_product, b_product])
        db.flush()

        def event(owner, entity, who):
            return AuditEvent(
                organization_id=owner,
                event_type="RECORD_ARCHIVED",
                entity_type="PRODUCT",
                entity_id=entity,
                actor_id=who,
                changed_fields="active",
            )

        db.add(event(b.id, b_product.id, actor.id))
        db.flush()
        page = PaginationParams(page=1, page_size=20, sort_order="desc")
        assert StatusHistoryRepository(db, b.id).list_audit_entries(page).total == 1
        assert (
            StatusHistoryRepository(db, LEGACY_ORGANIZATION_ID)
            .list_audit_entries(page)
            .total
            == 0
        )

        with (
            pytest.raises(IntegrityError, match="audit entity ownership mismatch"),
            db.begin_nested(),
        ):
            db.add(event(b.id, a_product.id, actor.id))
            db.flush()
        with (
            pytest.raises(IntegrityError, match="fk_audit_events__organization_actor"),
            db.begin_nested(),
        ):
            db.add(event(b.id, b_product.id, other_actor.id))
            db.flush()
