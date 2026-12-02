"""Administrative audit rows must retain their organization and source ownership."""

import uuid
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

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
from tests.integration.auth_helpers import issue_session_headers


def test_audit_is_scoped_and_rejects_foreign_entity_and_actor(client, session_factory):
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

        connection = db.connection()
        revision = import_module(
            "migrations.versions.20261201_0062_organization_audit_append_only"
        )
        snapshot = text("SELECT * FROM audit_events ORDER BY id")
        before = db.execute(snapshot).all()
        with Operations.context(MigrationContext.configure(connection)):
            revision.downgrade()
            assert db.execute(snapshot).all() == before
            revision.upgrade()
        assert db.execute(snapshot).all() == before

        for table, column in (
            ("audit_events", "changed_fields"),
            ("platform_audit_events", "reason"),
        ):
            for statement in (
                f"UPDATE {table} SET {column} = {column}",
                f"DELETE FROM {table}",
                f"TRUNCATE {table}",
            ):
                with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
                    db.execute(text(statement))
        assert db.execute(snapshot).all() == before
        db.add(event(LEGACY_ORGANIZATION_ID, a_product.id, actor.id))
        db.flush()
        actor_id, own_id, foreign_id = actor.id, a_product.id, b_product.id
        db.commit()

    headers = issue_session_headers(session_factory, actor_id)

    def history(identifier):
        return client.get(
            "/api/v1/record-history",
            params={"entity_type": "PRODUCT", "entity_id": str(identifier)},
            headers=headers,
        )

    own = history(own_id)
    assert own.status_code == 200, own.text
    assert own.json()["total"] == 1
    foreign = history(foreign_id)
    assert foreign.status_code == 404, foreign.text
    assert foreign.json()["code"] == "RECORD_NOT_FOUND"
