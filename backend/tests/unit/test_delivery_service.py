import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.pagination import PaginationParams
from app.modules.access_profiles.models import AccessProfile
from app.modules.customers.models import Customer, CustomerAddress
from app.modules.deliveries.cancellation_service import TripCancellation
from app.modules.deliveries.exception_models import DeliveryException
from app.modules.deliveries.models import Delivery, Trip
from app.modules.deliveries.repository import TripRepository
from app.modules.deliveries.schemas import TripCreate
from app.modules.deliveries.service import (
    DeliveryNotFoundError,
    DeliveryReceiptHistoryInvalidError,
    DeliveryReceiptNotAvailableError,
    DeliveryStatusTransitionNotAllowedError,
    DeliveryTripNotInRouteError,
    TripAccessForbiddenError,
    TripDeliveriesNotFinishedError,
    TripDriverInactiveError,
    TripLoadingNotFinishedError,
    TripLoadPlanAlreadyAssignedError,
    TripService,
)
from app.modules.drivers.models import (
    Driver,
    DriverDocument,
    DriverDocumentPolicy,
    DriverDocumentType,
)
from app.modules.load_planning.distribution_models import (
    LoadDistribution,
    LoadDistributionOrder,
    LoadDistributionPart,
    LoadDistributionVolume,
)
from app.modules.load_planning.models import LoadPlan, LoadPlanItem, LoadPlanOrder
from app.modules.loading.models import LoadingSession
from app.modules.orders.models import Order, OrderItem
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.organizations.repository import OrganizationMembershipRepository
from app.modules.products.models import Product
from app.modules.status_history.models import StatusHistory
from app.modules.trucks.models import (
    Truck,
    TruckDocument,
    TruckDocumentPolicy,
    TruckMaintenance,
)
from app.modules.trucks.service import TruckOperationConflictError
from app.modules.users.models import User

SQLITE_TABLES = (
    Driver.__table__,
    DriverDocumentType.__table__,
    DriverDocument.__table__,
    DriverDocumentPolicy.__table__,
    AccessProfile.__table__,
    User.__table__,
    Customer.__table__,
    CustomerAddress.__table__,
    Truck.__table__,
    TruckMaintenance.__table__,
    TruckDocument.__table__,
    TruckDocumentPolicy.__table__,
    Product.__table__,
    Order.__table__,
    OrderItem.__table__,
    StatusHistory.__table__,
    LoadPlan.__table__,
    LoadPlanOrder.__table__,
    LoadPlanItem.__table__,
    LoadDistribution.__table__,
    LoadDistributionOrder.__table__,
    LoadDistributionPart.__table__,
    LoadDistributionVolume.__table__,
    LoadingSession.__table__,
    Trip.__table__,
    Delivery.__table__,
    DeliveryException.__table__,
    TripCancellation.__table__,
)


class LoadingState:
    def __init__(self, *, finished: bool) -> None:
        self.finished = finished

    def is_load_plan_finished(self, load_plan_id: uuid.UUID) -> bool:
        del load_plan_id
        return self.finished


def create_user(
    db: Session,
    *,
    role: str,
    driver_id: uuid.UUID | None = None,
) -> User:
    user = User(
        name=f"Usuario {role}",
        email=f"{role.lower()}-{uuid.uuid4()}@example.test",
        password_hash="hash-ficticio",
        role=role,
        driver_id=driver_id,
        active=True,
    )
    db.add(user)
    db.flush()
    if db.get_bind().dialect.name == "postgresql":
        OrganizationMembershipRepository(db).sync_legacy_membership(user)
    return user


def seed_operational_plan(
    db: Session,
    *,
    driver_active: bool = True,
) -> tuple[User, Driver, LoadPlan, list[Order]]:
    driver = Driver(
        name="Motorista Ficticio",
        document=f"DOC-{uuid.uuid4().hex[:28]}",
        phone="5500000000000",
        license_number=f"CNH-{uuid.uuid4().hex[:28]}",
        license_category="D",
        active=driver_active,
    )
    customer = Customer(
        name="Cliente Ficticio",
        document=f"CNPJ-{uuid.uuid4().hex[:27]}",
        address="Rua Exemplo, 100",
        city="Sao Paulo",
        state="SP",
    )
    truck = Truck(
        plate=f"T{uuid.uuid4().hex[:6]}",
        model="Bau de teste",
        internal_width_cm=100,
        internal_height_cm=100,
        internal_length_cm=100,
        max_weight_kg=Decimal("1000.00"),
        active=True,
    )
    product = Product(
        code=f"P-{uuid.uuid4()}",
        name="Caixa de teste",
        width_cm=10,
        height_cm=10,
        length_cm=10,
        weight_kg=Decimal("1.000"),
        fragile=False,
        stackable=True,
        rotation_allowed=True,
    )
    db.add_all((driver, customer, truck, product))
    db.flush()

    manager = create_user(db, role="LOGISTICS_MANAGER")
    orders = [
        Order(
            customer_id=customer.id,
            status="PLANNED",
            priority="NORMAL",
            delivery_address=f"Rua Exemplo, {number}",
            items=[
                OrderItem(
                    product_id=product.id,
                    quantity=1,
                    delivery_sequence=delivery_sequence,
                )
            ],
        )
        for number, delivery_sequence in ((200, 20), (100, 10))
    ]
    db.add_all(orders)
    db.flush()
    plan = LoadPlan(
        truck_id=truck.id,
        status="APPROVED",
        truck_snapshot_plate=truck.plate,
        truck_snapshot_model=truck.model,
        truck_snapshot_internal_width_cm=100,
        truck_snapshot_internal_height_cm=100,
        truck_snapshot_internal_length_cm=100,
        truck_snapshot_max_weight_kg=Decimal("1000.00"),
        internal_volume_cm3=1_000_000,
        used_volume_cm3=2_000,
        occupancy_percent=Decimal("0.20"),
        total_weight_kg=Decimal("2.000"),
        loaded_count=2,
        unloaded_count=0,
        algorithm_version="test-v1",
        approved_at=datetime.now(UTC),
        orders=[LoadPlanOrder(order_id=order.id) for order in orders],
    )
    db.add(plan)
    db.commit()
    return manager, driver, plan, orders


def create_trip(
    db: Session,
    *,
    loading_finished: bool = False,
) -> tuple[TripService, User, Driver, Trip, list[Order]]:
    manager, driver, plan, orders = seed_operational_plan(db)
    service = TripService(
        db,
        loading_reference_service=LoadingState(finished=loading_finished),
    )
    trip = service.create_trip(
        TripCreate(load_plan_id=plan.id, driver_id=driver.id),
        changed_by=manager.id,
    )
    return service, manager, driver, trip, orders


def test_create_trip_generates_deterministic_deliveries_and_history(
    db_session: Session,
) -> None:
    _service, _manager, _driver, trip, orders = create_trip(db_session)

    assert trip.status == "SCHEDULED"
    assert [delivery.sequence for delivery in trip.deliveries] == [1, 2]
    assert [delivery.order_id for delivery in trip.deliveries] == [
        orders[1].id,
        orders[0].id,
    ]
    history = db_session.scalars(select(StatusHistory)).all()
    assert [(row.entity_type, row.new_status) for row in history].count(
        ("TRIP", "SCHEDULED")
    ) == 1
    assert [(row.entity_type, row.new_status) for row in history].count(
        ("DELIVERY", "PENDING")
    ) == 2


def test_trip_repository_lists_paginated_filtered_and_deterministic(
    db_session: Session,
) -> None:
    _service, _manager, first_driver, first_trip, _orders = create_trip(db_session)
    _service, _manager, second_driver, second_trip, _orders = create_trip(db_session)
    shared_created_at = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)
    first_trip.created_at = shared_created_at
    second_trip.created_at = shared_created_at
    db_session.commit()
    repository = TripRepository(db_session)

    ascending = repository.list(PaginationParams(page=1, page_size=1, sort_order="asc"))
    filtered = repository.list(
        PaginationParams(page=1, page_size=20, sort_order="desc"),
        driver_id=first_driver.id,
    )

    expected_first = min((first_trip, second_trip), key=lambda trip: trip.id.int)
    assert ascending.total == 2
    assert ascending.total_pages == 2
    assert [item.trip.id for item in ascending.items] == [expected_first.id]
    assert ascending.items[0].delivery_count == 2
    assert filtered.total == 1
    assert [item.trip.id for item in filtered.items] == [first_trip.id]
    assert filtered.items[0].delivery_count == 2
    assert second_driver.id != first_driver.id


def test_trip_service_lists_all_for_privileged_roles_and_only_own_for_driver(
    db_session: Session,
) -> None:
    first_service, manager, first_driver, first_trip, _orders = create_trip(db_session)
    _service, _manager, second_driver, second_trip, _orders = create_trip(db_session)
    admin = create_user(db_session, role="ADMIN")
    driver_user = create_user(db_session, role="DRIVER", driver_id=first_driver.id)
    db_session.commit()
    pagination = PaginationParams(page=1, page_size=20, sort_order="desc")

    manager_result = first_service.list_trips(pagination, current_user=manager)
    admin_result = first_service.list_trips(pagination, current_user=admin)
    driver_result = first_service.list_trips(pagination, current_user=driver_user)

    expected_ids = {first_trip.id, second_trip.id}
    assert {item.trip.id for item in manager_result.items} == expected_ids
    assert {item.trip.id for item in admin_result.items} == expected_ids
    assert [item.trip.id for item in driver_result.items] == [first_trip.id]
    assert second_driver.id != first_driver.id


def test_trip_service_listing_fails_closed_for_invalid_driver_scope(
    db_session: Session,
) -> None:
    service, _manager, driver, _trip, _orders = create_trip(db_session)
    unlinked_driver = create_user(db_session, role="DRIVER")
    linked_driver = create_user(db_session, role="DRIVER", driver_id=driver.id)
    checker = create_user(db_session, role="CHECKER")
    db_session.commit()
    pagination = PaginationParams(page=1, page_size=20, sort_order="desc")

    for forbidden_user in (unlinked_driver, checker):
        with pytest.raises(TripAccessForbiddenError):
            service.list_trips(pagination, current_user=forbidden_user)

    driver.active = False
    db_session.commit()
    with pytest.raises(TripAccessForbiddenError):
        service.list_trips(pagination, current_user=linked_driver)


def test_create_trip_rejects_inactive_driver_and_duplicate_plan(
    db_session: Session,
) -> None:
    manager, driver, plan, _orders = seed_operational_plan(
        db_session,
        driver_active=False,
    )
    service = TripService(db_session)
    data = TripCreate(load_plan_id=plan.id, driver_id=driver.id)

    with pytest.raises(TripDriverInactiveError):
        service.create_trip(data, changed_by=manager.id)

    driver.active = True
    db_session.commit()
    service.create_trip(data, changed_by=manager.id)
    with pytest.raises(TripLoadPlanAlreadyAssignedError):
        service.create_trip(data, changed_by=manager.id)


def test_trip_start_requires_finished_loading(db_session: Session) -> None:
    service, manager, _driver, trip, _orders = create_trip(db_session)

    with pytest.raises(TripLoadingNotFinishedError):
        service.change_trip_status(trip.id, "IN_ROUTE", current_user=manager)

    assert db_session.get(Trip, trip.id).status == "SCHEDULED"


def test_delivery_cannot_advance_before_trip_is_in_route(db_session: Session) -> None:
    service, manager, _driver, trip, _orders = create_trip(db_session)

    with pytest.raises(DeliveryTripNotInRouteError):
        service.change_delivery_status(
            trip.deliveries[0].id,
            "IN_DELIVERY",
            current_user=manager,
        )


def test_complete_operational_flow_updates_orders_timestamps_and_history(
    db_session: Session,
) -> None:
    service, manager, _driver, trip, orders = create_trip(
        db_session,
        loading_finished=True,
    )

    trip = service.change_trip_status(trip.id, "IN_ROUTE", current_user=manager)
    assert trip.started_at is not None
    assert {db_session.get(Order, order.id).status for order in orders} == {
        "IN_TRANSIT"
    }

    with pytest.raises(TripDeliveriesNotFinishedError):
        service.change_trip_status(trip.id, "FINISHED", current_user=manager)

    for delivery in trip.deliveries:
        service.change_delivery_status(
            delivery.id,
            "IN_DELIVERY",
            current_user=manager,
        )
        delivered = service.change_delivery_status(
            delivery.id,
            "DELIVERED",
            current_user=manager,
        )
        assert delivered.delivered_at is not None
        assert db_session.get(Order, delivery.order_id).status == "DELIVERED"

    finished = service.change_trip_status(trip.id, "FINISHED", current_user=manager)

    assert finished.finished_at is not None
    assert finished.finished_at >= finished.started_at
    assert len(db_session.scalars(select(StatusHistory)).all()) == 13


def prepare_receipt_delivery(db: Session):
    service, manager, driver, trip, orders = create_trip(db, loading_finished=True)
    service.change_trip_status(trip.id, "IN_ROUTE", current_user=manager)
    delivery = trip.deliveries[0]
    service.change_delivery_status(delivery.id, "IN_DELIVERY", current_user=manager)
    return service, manager, driver, trip, delivery, orders


def test_receipt_registers_atomic_completion_and_original_responsible(
    db_session: Session,
) -> None:
    service, manager, driver, trip, delivery, orders = prepare_receipt_delivery(
        db_session
    )
    own_user = create_user(db_session, role="DRIVER", driver_id=driver.id)
    db_session.commit()
    history_count = len(db_session.scalars(select(StatusHistory)).all())

    receipt = service.register_delivery_receipt(delivery.id, current_user=own_user)
    repeated = service.register_delivery_receipt(delivery.id, current_user=manager)
    queried = service.get_delivery_receipt(delivery.id, current_user=manager)

    assert repeated == queried == receipt
    assert receipt.delivery_id == delivery.id
    assert receipt.trip_id == trip.id
    assert receipt.order_id == delivery.order_id
    assert receipt.driver_id == driver.id
    assert receipt.recorded_by == own_user.id
    assert receipt.delivered_at.tzinfo == UTC
    assert receipt.recorded_at.tzinfo == UTC
    history = db_session.get(StatusHistory, receipt.id)
    assert history.entity_type == "DELIVERY"
    assert history.entity_id == delivery.id
    assert history.changed_by == own_user.id
    assert db_session.get(Order, delivery.order_id).status == "DELIVERED"
    assert db_session.get(Order, orders[0].id).status == "IN_TRANSIT"
    assert len(db_session.scalars(select(StatusHistory)).all()) == history_count + 2


def test_receipt_available_for_existing_status_flow_and_after_trip_finishes(
    db_session: Session,
) -> None:
    service, manager, _driver, trip, first_delivery, _orders = prepare_receipt_delivery(
        db_session
    )
    service.change_delivery_status(first_delivery.id, "DELIVERED", current_user=manager)
    receipt = service.get_delivery_receipt(first_delivery.id, current_user=manager)
    for delivery in trip.deliveries[1:]:
        service.change_delivery_status(delivery.id, "IN_DELIVERY", current_user=manager)
        service.register_delivery_receipt(delivery.id, current_user=manager)
    service.change_trip_status(trip.id, "FINISHED", current_user=manager)
    assert (
        service.register_delivery_receipt(first_delivery.id, current_user=manager)
        == receipt
    )


def test_receipt_rejects_missing_delivery_and_skipped_state(
    db_session: Session,
) -> None:
    service, manager, _driver, trip, _orders = create_trip(db_session)
    with pytest.raises(DeliveryNotFoundError):
        service.register_delivery_receipt(uuid.uuid4(), current_user=manager)
    with pytest.raises(DeliveryNotFoundError):
        service.get_delivery_receipt(uuid.uuid4(), current_user=manager)
    with pytest.raises(DeliveryStatusTransitionNotAllowedError):
        service.register_delivery_receipt(trip.deliveries[0].id, current_user=manager)
    with pytest.raises(DeliveryReceiptNotAvailableError):
        service.get_delivery_receipt(trip.deliveries[0].id, current_user=manager)


def test_receipt_rejects_first_completion_outside_route(db_session: Session) -> None:
    service, manager, _driver, trip, delivery, _orders = prepare_receipt_delivery(
        db_session
    )
    trip.status = "SCHEDULED"
    trip.started_at = None
    db_session.commit()
    with pytest.raises(DeliveryTripNotInRouteError):
        service.register_delivery_receipt(delivery.id, current_user=manager)
    assert db_session.get(Delivery, delivery.id).status == "IN_DELIVERY"


def test_receipt_denies_unlinked_inactive_and_wrong_role_before_history(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _manager, driver, _trip, delivery, _orders = prepare_receipt_delivery(
        db_session
    )
    checker = create_user(db_session, role="CHECKER")
    unlinked = create_user(db_session, role="DRIVER")
    linked = create_user(db_session, role="DRIVER", driver_id=driver.id)
    driver.active = False
    db_session.commit()

    def forbidden_history(*_args, **_kwargs):
        raise AssertionError("history must not be read before authorization")

    monkeypatch.setattr(
        service.status_history_service, "list_status_history", forbidden_history
    )
    for user in (checker, unlinked, linked):
        with pytest.raises(TripAccessForbiddenError):
            service.register_delivery_receipt(delivery.id, current_user=user)
    for user in (checker, unlinked, linked):
        with pytest.raises(TripAccessForbiddenError):
            service.get_delivery_receipt(delivery.id, current_user=user)


@pytest.mark.parametrize("invalid_history", ("missing", "unattributed", "duplicate"))
def test_receipt_fails_closed_for_incomplete_legacy_history(
    db_session: Session, invalid_history: str
) -> None:
    service, manager, _driver, _trip, delivery, _orders = prepare_receipt_delivery(
        db_session
    )
    receipt = service.register_delivery_receipt(delivery.id, current_user=manager)
    history = db_session.get(StatusHistory, receipt.id)
    if invalid_history == "missing":
        db_session.delete(history)
    elif invalid_history == "unattributed":
        history.changed_by = None
    else:
        db_session.add(
            StatusHistory(
                organization_id=LEGACY_ORGANIZATION_ID,
                entity_type="DELIVERY",
                entity_id=delivery.id,
                old_status="IN_DELIVERY",
                new_status="DELIVERED",
                changed_by=manager.id,
            )
        )
    db_session.commit()
    for operation in (service.get_delivery_receipt, service.register_delivery_receipt):
        with pytest.raises(DeliveryReceiptHistoryInvalidError):
            operation(delivery.id, current_user=manager)
    assert db_session.get(Delivery, delivery.id).delivered_at is not None


@pytest.mark.parametrize("failure_at", ("history", "projection"))
def test_receipt_failure_rolls_back_delivery_order_and_history(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, failure_at: str
) -> None:
    service, manager, _driver, _trip, delivery, _orders = prepare_receipt_delivery(
        db_session
    )
    history_count = len(db_session.scalars(select(StatusHistory)).all())

    def fail(*_args, **_kwargs):
        raise RuntimeError("falha ficticia no comprovante")

    if failure_at == "projection":
        monkeypatch.setattr(service, "_build_delivery_receipt", fail)
    else:
        original_stage = service.status_history_service.stage_status_change

        def fail_delivery_history(data):
            if data.entity_type == "DELIVERY":
                fail()
            return original_stage(data)

        monkeypatch.setattr(
            service.status_history_service, "stage_status_change", fail_delivery_history
        )
    with pytest.raises(RuntimeError, match="falha ficticia"):
        service.register_delivery_receipt(delivery.id, current_user=manager)
    db_session.expire_all()
    assert db_session.get(Delivery, delivery.id).status == "IN_DELIVERY"
    assert db_session.get(Delivery, delivery.id).delivered_at is None
    assert db_session.get(Order, delivery.order_id).status == "IN_TRANSIT"
    assert len(db_session.scalars(select(StatusHistory)).all()) == history_count


def test_linked_active_driver_can_access_only_own_trip(db_session: Session) -> None:
    service, _manager, driver, trip, _orders = create_trip(db_session)
    own_user = create_user(db_session, role="DRIVER", driver_id=driver.id)
    other_driver = Driver(
        name="Outro Motorista",
        document=f"DOC-{uuid.uuid4()}",
        phone="5511111111111",
        license_number=f"CNH-{uuid.uuid4()}",
        active=True,
    )
    db_session.add(other_driver)
    db_session.flush()
    other_user = create_user(db_session, role="DRIVER", driver_id=other_driver.id)
    unlinked_user = create_user(db_session, role="DRIVER")
    db_session.commit()

    assert service.get_trip(trip.id, current_user=own_user).id == trip.id
    for forbidden_user in (other_user, unlinked_user):
        with pytest.raises(TripAccessForbiddenError):
            service.get_trip(trip.id, current_user=forbidden_user)

    driver.active = False
    db_session.commit()
    with pytest.raises(TripAccessForbiddenError):
        service.get_trip(trip.id, current_user=own_user)


def test_history_failure_rolls_back_trip_and_orders(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, manager, _driver, trip, orders = create_trip(
        db_session,
        loading_finished=True,
    )

    def fail_history(*_args, **_kwargs) -> None:
        raise RuntimeError("falha ficticia no historico")

    monkeypatch.setattr(
        service.status_history_service,
        "stage_status_change",
        fail_history,
    )

    with pytest.raises(RuntimeError, match="falha ficticia"):
        service.change_trip_status(trip.id, "IN_ROUTE", current_user=manager)

    db_session.expire_all()
    assert db_session.get(Trip, trip.id).status == "SCHEDULED"
    assert {db_session.get(Order, order.id).status for order in orders} == {"PLANNED"}


def test_create_trip_rejects_truck_reserved_by_other_plan(
    db_session: Session,
) -> None:
    first_manager, first_driver, first_plan, _ = seed_operational_plan(db_session)
    second_manager, second_driver, second_plan, _ = seed_operational_plan(db_session)

    second_plan.truck_id = first_plan.truck_id
    db_session.commit()

    service = TripService(db_session)

    first_trip = service.create_trip(
        TripCreate(
            load_plan_id=first_plan.id,
            driver_id=first_driver.id,
        ),
        changed_by=first_manager.id,
    )

    assert first_trip.status == "SCHEDULED"

    with pytest.raises(TruckOperationConflictError) as exc_info:
        service.create_trip(
            TripCreate(
                load_plan_id=second_plan.id,
                driver_id=second_driver.id,
            ),
            changed_by=second_manager.id,
        )

    assert exc_info.value.truck_id == first_plan.truck_id
