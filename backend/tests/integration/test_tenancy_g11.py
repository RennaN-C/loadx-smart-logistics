"""G11 persistence on PostgreSQL, regardless of the operational activation gate."""

import uuid
from datetime import UTC, datetime, timedelta
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.pagination import PaginationParams
from app.modules.external_commands.repository import ExternalCommandRepository
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    Organization,
    OrganizationMembership,
)
from app.modules.organizations.repository import OrganizationMembershipRepository
from app.modules.products.models import Product
from app.modules.registration_imports.models import RegistrationImport
from app.modules.registration_imports.repository import ImportRepository
from app.modules.users.models import User

MIGRATION = import_module("migrations.versions.20261129_0058_scope_ingress")


def _actor_and_other(db, *, with_membership=True):
    actor = User(
        name="Teste G11",
        email=f"{uuid.uuid4()}@example.test",
        password_hash="unused",
        role="LOGISTICS_MANAGER",
        active=True,
    )
    other = Organization(
        legal_name="Empresa B", display_name="Empresa B", status="ACTIVE"
    )
    db.add_all([actor, other])
    db.flush()
    OrganizationMembershipRepository(db).sync_legacy_membership(actor)
    if with_membership:
        db.add(
            OrganizationMembership(
                user_id=actor.id,
                organization_id=other.id,
                role=actor.role,
                status="ACTIVE",
            )
        )
        db.flush()
    return actor.id, other.id


def _claim(repository, user_id):
    return repository.claim(
        integration_id="test-provider",
        event_hash="a" * 64,
        fingerprint="b" * 64,
        user_id=user_id,
        command="START_TRIP",
        expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )


def _candidate(organization_id, actor, event_id):
    return RegistrationImport(
        id=uuid.uuid4(),
        organization_id=organization_id,
        entity_type="products",
        recorded_by=actor,
        event_id=event_id,
        sha256="a" * 64,
        fingerprint="b" * 64,
        row_count=0,
    )


def test_same_external_identity_has_independent_receipts_per_organization(
    session_factory,
):
    with session_factory() as db:
        actor, other = _actor_and_other(db)
        legacy = ExternalCommandRepository(db, LEGACY_ORGANIZATION_ID)
        foreign = ExternalCommandRepository(db, other)
        a, claimed_a = _claim(legacy, actor)
        b, claimed_b = _claim(foreign, actor)
        replay, claimed_replay = _claim(legacy, actor)

        assert claimed_a and claimed_b and not claimed_replay
        assert a.id != b.id and replay.id == a.id
        assert a.organization_id == LEGACY_ORGANIZATION_ID
        assert b.organization_id == other


def test_import_receipts_and_pagination_are_scoped_to_organization(session_factory):
    with session_factory() as db:
        actor, other = _actor_and_other(db)
        event_id = uuid.uuid4()
        legacy = ImportRepository(db, LEGACY_ORGANIZATION_ID)
        foreign = ImportRepository(db, other)
        a, _ = legacy.claim(_candidate(LEGACY_ORGANIZATION_ID, actor, event_id))
        b, conceded = foreign.claim(_candidate(other, actor, event_id))
        assert conceded and a.id != b.id
        for row in (a, b):
            row.status = "REJECTED"
            row.errors = [{"line": 0, "code": "EMPTY_FILE"}]
        db.flush()

        assert legacy.get(b.id) is None and foreign.get(a.id) is None
        assert legacy.get(a.id).id == a.id
        assert [
            item.id
            for item in legacy.list(
                PaginationParams(page=1, page_size=10, sort_order="desc"), None
            ).items
        ] == [a.id]


def test_receipts_require_membership_in_target_organization(session_factory):
    with session_factory() as db:
        actor, other = _actor_and_other(db, with_membership=False)
        with (
            pytest.raises(
                IntegrityError, match="fk_external_commands__organization_actor"
            ),
            db.begin_nested(),
        ):
            _claim(ExternalCommandRepository(db, other), actor)
        with (
            pytest.raises(
                IntegrityError, match="fk_registration_imports__organization_actor"
            ),
            db.begin_nested(),
        ):
            ImportRepository(db, other).claim(_candidate(other, actor, uuid.uuid4()))


def _product(db, organization_id):
    product = Product(
        organization_id=organization_id,
        code=uuid.uuid4().hex,
        name="Teste G11",
        width_cm=1,
        length_cm=1,
        height_cm=1,
        weight_kg=1,
    )
    db.add(product)
    db.flush()
    return product.id


def test_import_results_reject_a_foreign_record_id_in_postgresql(session_factory):
    with session_factory() as db:
        actor, other = _actor_and_other(db)
        other_product = _product(db, other)
        own_product = _product(db, LEGACY_ORGANIZATION_ID)
        repository = ImportRepository(db, LEGACY_ORGANIZATION_ID)
        receipt = _candidate(LEGACY_ORGANIZATION_ID, actor, uuid.uuid4())
        receipt.row_count = 1
        row, _ = repository.claim(receipt)

        with (
            pytest.raises(IntegrityError, match="result ownership cannot be proven"),
            db.begin_nested(),
        ):
            row.status = "COMPLETED"
            row.created_count = 1
            row.records = [{"line": 1, "id": str(other_product)}]
            db.flush()

        row.status = "COMPLETED"
        row.created_count = 1
        row.records = [{"line": 1, "id": str(own_product)}]
        db.flush()
        assert repository.get(row.id).records == [{"line": 1, "id": str(own_product)}]


def test_migration_round_trips_receipts_with_legacy_provenance(session_factory):
    with (
        session_factory() as db,
        Operations.context(MigrationContext.configure(db.connection())),
    ):
        actor, _ = _actor_and_other(db)
        command, _ = _claim(
            ExternalCommandRepository(db, LEGACY_ORGANIZATION_ID), actor
        )
        imported, _ = ImportRepository(db, LEGACY_ORGANIZATION_ID).claim(
            _candidate(LEGACY_ORGANIZATION_ID, actor, uuid.uuid4())
        )
        command_id, imported_id = command.id, imported.id
        MIGRATION.downgrade()
        MIGRATION.upgrade()

        for table, row_id in (
            ("external_commands", command_id),
            ("registration_imports", imported_id),
        ):
            assert (
                db.scalar(
                    text(f"SELECT organization_id FROM {table} WHERE id=:id"),
                    {"id": row_id},
                )
                == LEGACY_ORGANIZATION_ID
            )


def test_migration_downgrade_refuses_nonlegacy_receipts(session_factory):
    with session_factory() as db:
        actor, other = _actor_and_other(db)
        imported, _ = ImportRepository(db, other).claim(
            _candidate(other, actor, uuid.uuid4())
        )
        with (
            pytest.raises(DBAPIError, match="G11 nonlegacy ingress"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            MIGRATION.downgrade()
        assert (
            db.scalar(
                select(RegistrationImport.organization_id).where(
                    RegistrationImport.id == imported.id
                )
            )
            == other
        )
