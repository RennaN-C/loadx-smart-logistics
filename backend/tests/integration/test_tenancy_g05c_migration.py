"""PostgreSQL 16 migration guards and lossless legacy recovery backfill."""

import uuid
from datetime import UTC, datetime
from importlib import import_module
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.modules.customers.models import Customer
from app.modules.orders.models import Order
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.users.models import User

migration = import_module(
    "migrations.versions.20261126_0045_expand_optimization_ownership"
)
contract = import_module(
    "migrations.versions.20261126_0046_contract_optimization_ownership"
)


def _run(db, operation):
    with Operations.context(MigrationContext.configure(db.connection())):
        if operation == "downgrade":
            _drop_g06(db)
            if _primary_key(db)[0] == "organization_id":
                contract.downgrade()
        getattr(migration, operation)()


def _drop_g06(db):
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("audit_events")
    }:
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
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("external_commands")
    }:
        import_module("migrations.versions.20261129_0058_scope_ingress").downgrade()
    if inspect(db.connection()).has_table("organization_notification_preferences"):
        import_module(
            "migrations.versions.20261129_0057_scope_notification_preferences"
        ).downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("operational_notifications")
    }:
        import_module(
            "migrations.versions.20261129_0056_scope_notifications"
        ).downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("delivery_evidences")
    }:
        import_module(
            "migrations.versions.20261129_0055_scope_delivery_evidences"
        ).downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("status_history")
    }:
        import_module(
            "migrations.versions.20261129_0054_scope_status_history"
        ).downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("operational_attachments")
    }:
        import_module(
            "migrations.versions.20261129_0053_scope_operational_attachments"
        ).downgrade()
    if "organization_id" in {
        column["name"] for column in inspect(db.connection()).get_columns("occurrences")
    }:
        import_module("migrations.versions.20261128_0052_scope_occurrences").downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("trip_interruption_events")
    }:
        import_module(
            "migrations.versions.20261128_0051_scope_delivery_trip_events"
        ).downgrade()
    if "organization_id" in {
        column["name"] for column in inspect(db.connection()).get_columns("deliveries")
    }:
        import_module("migrations.versions.20261128_0050_scope_deliveries").downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("loading_sessions")
    }:
        import_module(
            "migrations.versions.20261126_0048_scope_loading_sessions"
        ).downgrade()
    if "organization_id" in {
        column["name"]
        for column in inspect(db.connection()).get_columns("load_distributions")
    }:
        import_module(
            "migrations.versions.20261126_0047_scope_load_distributions"
        ).downgrade()


def _contract_down(db):
    _drop_g06(db)
    contract.downgrade()


def _primary_key(db):
    return inspect(db.connection()).get_pk_constraint("optimization_requests")[
        "constrained_columns"
    ]


def _organization(db):
    # This fixture runs against the historical schema, before revision 0061.
    identifier = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO organizations(id, legal_name, display_name, status, is_legacy) "
            "VALUES (:id, :legal_name, :display_name, 'PENDING', false)"
        ),
        {
            "id": identifier,
            "legal_name": "Empresa fictícia G05-C",
            "display_name": "G05-C",
        },
    )
    return identifier


def _historical_request(
    db, owner_id=LEGACY_ORGANIZATION_ID, *, member=True, parent=True
):
    user = User(
        name="Ator fictício",
        email=f"{uuid.uuid4().hex}@example.test",
        password_hash="unused-test-hash",
        role="CHECKER",
        active=True,
    )
    db.add(user)
    db.flush()
    if member:
        db.add(
            OrganizationMembership(
                organization_id=LEGACY_ORGANIZATION_ID,
                user_id=user.id,
                role="CHECKER",
                status="ACTIVE",
            )
        )
    distribution_id = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO load_distributions(id,status,created_by) "
            "VALUES (:id,'CANCELED',:actor)"
        ),
        {"id": distribution_id, "actor": user.id},
    )
    if parent:
        customer = Customer(
            organization_id=owner_id,
            name="Cliente fictício G05-C",
            document=f"{uuid.uuid4().int % 10**14:014d}",
            address="Rua de Teste",
            city="Curitiba",
            state="PR",
        )
        db.add(customer)
        db.flush()
        order = Order(
            organization_id=owner_id,
            customer_id=customer.id,
            status="DRAFT",
            priority="NORMAL",
            delivery_address="Rua de Teste",
        )
        db.add(order)
        db.flush()
        db.execute(
            text(
                "INSERT INTO load_distribution_orders(distribution_id,order_id,active) "
                "VALUES (:distribution,:order,false)"
            ),
            {"distribution": distribution_id, "order": order.id},
        )
    values = {
        "user": user.id,
        "key": uuid.uuid4(),
        "distribution": distribution_id,
        "hash": "a" * 64,
        "created": datetime(2026, 11, 14, 12, 30, tzinfo=UTC),
    }
    db.execute(
        text(
            "INSERT INTO optimization_requests "
            "(user_id, request_key, distribution_id, payload_hash, created_at) "
            "VALUES (:user, :key, :distribution, :hash, :created)"
        ),
        values,
    )
    return values


def _rows(db):
    return db.execute(
        text(
            "SELECT user_id, request_key, distribution_id, payload_hash, created_at "
            "FROM optimization_requests ORDER BY user_id, request_key"
        )
    ).all()


def test_upgrade_and_downgrade_preserve_historical_requests(session_factory):
    with session_factory() as db:
        _run(db, "downgrade")
        _historical_request(db)
        _historical_request(db)
        before = _rows(db)
        _run(db, "upgrade")
        assert _rows(db) == before
        assert db.execute(
            text("SELECT DISTINCT organization_id FROM optimization_requests")
        ).scalars().all() == [LEGACY_ORGANIZATION_ID]
        columns = inspect(db.connection()).get_columns("optimization_requests")
        organization = next(c for c in columns if c["name"] == "organization_id")
        assert organization["nullable"] is False
        assert str(LEGACY_ORGANIZATION_ID) in organization["default"]
        assert inspect(db.connection()).get_pk_constraint("optimization_requests")[
            "constrained_columns"
        ] == ["user_id", "request_key"]
        _run(db, "downgrade")
        assert _rows(db) == before
        _run(db, "upgrade")
        assert _rows(db) == before


@pytest.mark.parametrize(
    "invalid", ["foreign", "mixed", "missing_membership", "no_parents"]
)
def test_upgrade_refuses_unproven_or_cross_organization_ownership(
    session_factory, invalid
):
    with session_factory() as db:
        _run(db, "downgrade")
        other = _organization(db)
        values = _historical_request(
            db,
            owner_id=other
            if invalid in {"foreign", "mixed"}
            else LEGACY_ORGANIZATION_ID,
            member=invalid != "missing_membership",
            parent=invalid != "no_parents",
        )
        if invalid == "mixed":
            second = _historical_request(db)
            db.execute(
                text(
                    "UPDATE load_distribution_orders SET distribution_id=:target "
                    "WHERE distribution_id=:source"
                ),
                {"target": values["distribution"], "source": second["distribution"]},
            )
            db.execute(
                text("DELETE FROM optimization_requests WHERE request_key=:key"),
                {"key": second["key"]},
            )
        before = _rows(db)
        with (
            pytest.raises(DBAPIError, match="G05-C upgrade refused"),
            db.begin_nested(),
        ):
            _run(db, "upgrade")
        assert _rows(db) == before
        assert "organization_id" not in {
            c["name"]
            for c in inspect(db.connection()).get_columns("optimization_requests")
        }


def test_bridge_refuses_nonlegacy_even_with_valid_membership(session_factory):
    with session_factory() as db:
        _run(db, "downgrade")
        values = _historical_request(db)
        _run(db, "upgrade")
        other = _organization(db)
        db.add(
            OrganizationMembership(
                organization_id=other,
                user_id=values["user"],
                role="CHECKER",
                status="ACTIVE",
            )
        )
        db.flush()
        with pytest.raises(IntegrityError) as exc, db.begin_nested():
            db.execute(
                text(
                    "UPDATE optimization_requests SET organization_id=:org WHERE request_key=:key"
                ),
                {"org": other, "key": values["key"]},
            )
        assert exc.value.orig.sqlstate == "23514"
        assert (
            exc.value.orig.diag.constraint_name
            == "ck_optimization_requests__bridge_legacy_only"
        )
        with pytest.raises(IntegrityError) as exc, db.begin_nested():
            db.execute(
                text(
                    "UPDATE optimization_requests SET organization_id=NULL WHERE request_key=:key"
                ),
                {"key": values["key"]},
            )
        assert exc.value.orig.sqlstate == "23502"


def test_contraction_requires_explicit_scope_and_has_lossless_legacy_rollback(
    session_factory,
):
    with (
        session_factory() as db,
        Operations.context(MigrationContext.configure(db.connection())),
    ):
        _contract_down(db)
        _historical_request(db)
        before = _rows(db)
        contract.upgrade()
        assert _primary_key(db) == ["organization_id", "user_id", "request_key"]
        columns = inspect(db.connection()).get_columns("optimization_requests")
        assert (
            next(c for c in columns if c["name"] == "organization_id")["default"]
            is None
        )
        with pytest.raises(IntegrityError) as exc, db.begin_nested():
            _historical_request(db)
        assert exc.value.orig.sqlstate == "23502"
        _contract_down(db)
        assert _primary_key(db) == ["user_id", "request_key"]
        assert _rows(db) == before
        _historical_request(db)
        assert len(_rows(db)) == len(before) + 1


def test_contraction_refuses_to_collapse_nonlegacy_history(session_factory):
    with (
        session_factory() as db,
        Operations.context(MigrationContext.configure(db.connection())),
    ):
        _contract_down(db)
        values = _historical_request(db)
        contract.upgrade()
        other = _organization(db)
        db.add(
            OrganizationMembership(
                organization_id=other,
                user_id=values["user"],
                role="CHECKER",
                status="ACTIVE",
            )
        )
        db.flush()
        db.execute(
            text(
                "UPDATE optimization_requests SET organization_id=:org WHERE request_key=:key"
            ),
            {"org": other, "key": values["key"]},
        )
        before = _rows(db)
        with (
            pytest.raises(DBAPIError, match="G05-C contract downgrade refused"),
            db.begin_nested(),
            Operations.context(MigrationContext.configure(db.connection())),
        ):
            _contract_down(db)
        assert _primary_key(db) == ["organization_id", "user_id", "request_key"]
        assert _rows(db) == before
        assert (
            db.scalar(
                text(
                    "SELECT organization_id FROM optimization_requests WHERE request_key=:key"
                ),
                {"key": values["key"]},
            )
            == other
        )


def _attach_plan(db, distribution_id, organization_id):
    from app.modules.load_planning.models import LoadPlan
    from app.modules.trucks.models import Truck

    truck = Truck(
        organization_id=organization_id,
        plate="G05C123",
        model="Frota fictícia",
        internal_width_cm=100,
        internal_height_cm=100,
        internal_length_cm=100,
        max_weight_kg=100,
    )
    db.add(truck)
    db.flush()
    plan = LoadPlan(
        organization_id=organization_id,
        truck_id=truck.id,
        status="REJECTED",
        truck_snapshot_plate=truck.plate,
        truck_snapshot_model=truck.model,
        truck_snapshot_internal_width_cm=100,
        truck_snapshot_internal_height_cm=100,
        truck_snapshot_internal_length_cm=100,
        truck_snapshot_max_weight_kg=100,
        internal_volume_cm3=1_000_000,
        used_volume_cm3=0,
        occupancy_percent=0,
        total_weight_kg=0,
        loaded_count=0,
        unloaded_count=1,
        algorithm_version="heuristic-v1",
    )
    db.add(plan)
    db.flush()
    part_id = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO load_distribution_parts(id,distribution_id,load_plan_id,status) "
            "VALUES (:id,:distribution,:plan,'CANCELED')"
        ),
        {"id": part_id, "distribution": distribution_id, "plan": plan.id},
    )
    return SimpleNamespace(id=part_id, load_plan_id=plan.id)


def test_upgrade_refuses_foreign_plan_even_with_legacy_orders(session_factory):
    with session_factory() as db:
        _run(db, "downgrade")
        other = _organization(db)
        values = _historical_request(db)
        part = _attach_plan(db, values["distribution"], other)
        before = _rows(db)
        with (
            pytest.raises(DBAPIError, match="G05-C upgrade refused"),
            db.begin_nested(),
        ):
            _run(db, "upgrade")
        assert _rows(db) == before
        assert (
            db.execute(
                text("SELECT load_plan_id FROM load_distribution_parts WHERE id=:id"),
                {"id": part.id},
            ).scalar_one()
            == part.load_plan_id
        )
        assert "organization_id" not in {
            c["name"]
            for c in inspect(db.connection()).get_columns("optimization_requests")
        }


@pytest.mark.parametrize("foreign", [False, True])
def test_upgrade_reconciles_full_volume_graph_and_preserves_its_identity(
    session_factory,
    foreign,
):
    from app.modules.orders.models import OrderItem
    from app.modules.products.models import Product

    with session_factory() as db:
        _run(db, "downgrade")
        organization_id = _organization(db) if foreign else LEGACY_ORGANIZATION_ID
        values = _historical_request(db, owner_id=organization_id)
        part = _attach_plan(db, values["distribution"], organization_id)
        order_id = db.execute(
            text(
                "SELECT order_id FROM load_distribution_orders WHERE distribution_id=:id"
            ),
            {"id": values["distribution"]},
        ).scalar_one()
        product = Product(
            organization_id=organization_id,
            code="G05C-MIGRATION",
            name="Volume fictício",
            width_cm=10,
            height_cm=10,
            length_cm=10,
            weight_kg=1,
            fragile=False,
            stackable=True,
            rotation_allowed=True,
        )
        db.add(product)
        db.flush()
        item = OrderItem(
            organization_id=organization_id,
            order_id=order_id,
            product_id=product.id,
            quantity=1,
            delivery_sequence=1,
        )
        db.add(item)
        db.flush()
        db.execute(
            text(
                "INSERT INTO load_distribution_volumes "
                "(distribution_id,order_item_id,volume_index,order_id,product_id,"
                "snapshot_quantity,part_id,active) "
                "VALUES (:distribution,:item,1,:order,:product,1,:part,false)"
            ),
            {
                "distribution": values["distribution"],
                "item": item.id,
                "order": order_id,
                "product": product.id,
                "part": part.id,
            },
        )
        before = _rows(db)
        graph_sql = text(
            "SELECT distribution_id, order_item_id, volume_index, order_id, "
            "product_id, snapshot_quantity, part_id, active "
            "FROM load_distribution_volumes WHERE distribution_id=:id"
        )
        graph_before = db.execute(graph_sql, {"id": values["distribution"]}).all()
        if foreign:
            with (
                pytest.raises(DBAPIError, match="G05-C upgrade refused"),
                db.begin_nested(),
            ):
                _run(db, "upgrade")
            assert _rows(db) == before
            assert (
                db.execute(graph_sql, {"id": values["distribution"]}).all()
                == graph_before
            )
            return
        _run(db, "upgrade")
        assert _rows(db) == before
        assert (
            db.execute(graph_sql, {"id": values["distribution"]}).all() == graph_before
        )
        _run(db, "downgrade")
        assert _rows(db) == before
        assert (
            db.execute(graph_sql, {"id": values["distribution"]}).all() == graph_before
        )
