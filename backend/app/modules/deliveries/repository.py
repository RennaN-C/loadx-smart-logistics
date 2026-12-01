import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, String, and_, asc, cast, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.pagination import PageResult, PaginationParams
from app.database.tenancy import organization_id_for
from app.modules.deliveries.models import Delivery, Trip
from app.shared.search import search_pattern


@dataclass(frozen=True, slots=True)
class TripListItem:
    trip: Trip
    delivery_count: int


class TripRepository:
    def __init__(self, db: Session, organization_id: uuid.UUID | None = None) -> None:
        self.db = db
        self.organization_id = organization_id_for(db, organization_id)
        organization_id = self.organization_id

    def ids_for_driver(self, driver_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
        return select(Trip.id).where(
            Trip.driver_id == driver_id, Trip.organization_id == self.organization_id
        )

    def get(self, trip_id: uuid.UUID) -> Trip | None:
        statement = (
            select(Trip)
            .options(selectinload(Trip.deliveries))
            .where(Trip.id == trip_id, Trip.organization_id == self.organization_id)
        )
        return self.db.scalar(statement)

    def list(
        self,
        pagination: PaginationParams,
        *,
        driver_id: uuid.UUID | None = None,
        search: str | None = None,
        status: str | None = None,
    ) -> PageResult[TripListItem]:
        direction = asc if pagination.sort_order == "asc" else desc
        filters = [Trip.organization_id == self.organization_id]
        if driver_id is not None:
            filters.append(Trip.driver_id == driver_id)
        if status is not None:
            filters.append(Trip.status == status)
        pattern = search_pattern(search)
        if pattern is not None:
            filters.append(cast(Trip.id, String).ilike(pattern, escape="\\"))
        total = (
            self.db.scalar(select(func.count()).select_from(Trip).where(*filters)) or 0
        )
        delivery_count = (
            select(func.count(Delivery.id))
            .where(
                Delivery.trip_id == Trip.id,
                Delivery.organization_id == Trip.organization_id,
            )
            .correlate(Trip)
            .scalar_subquery()
        )
        statement = (
            select(Trip, delivery_count.label("delivery_count"))
            .where(*filters)
            .order_by(direction(Trip.created_at), direction(Trip.id))
            .offset(pagination.offset)
            .limit(pagination.page_size)
        )
        items = tuple(
            TripListItem(trip=trip, delivery_count=delivery_total)
            for trip, delivery_total in self.db.execute(statement).all()
        )
        return PageResult.create(items, pagination, total)

    def count_trips_by_status(self) -> dict[str, int]:
        statement = (
            select(Trip.status, func.count(Trip.id))
            .where(Trip.organization_id == self.organization_id)
            .group_by(Trip.status)
            .order_by(Trip.status.asc())
        )
        return {
            status: int(total) for status, total in self.db.execute(statement).all()
        }

    def count_deliveries_by_status(self) -> dict[str, int]:
        statement = (
            select(Delivery.status, func.count(Delivery.id))
            .where(Delivery.organization_id == self.organization_id)
            .group_by(Delivery.status)
            .order_by(Delivery.status.asc())
        )
        return {
            status: int(total) for status, total in self.db.execute(statement).all()
        }

    def list_driver_trips(
        self,
        driver_id: uuid.UUID,
        *,
        statuses: Sequence[str],
        exclude_trip_id: uuid.UUID | None = None,
    ) -> Sequence[Trip]:
        statement = select(Trip).where(
            Trip.organization_id == self.organization_id,
            Trip.driver_id == driver_id,
            Trip.status.in_(statuses),
        )
        if exclude_trip_id is not None:
            statement = statement.where(Trip.id != exclude_trip_id)
        return self.db.scalars(statement.order_by(Trip.id).limit(2)).all()

    def get_for_update(self, trip_id: uuid.UUID) -> Trip | None:
        statement = (
            select(Trip)
            .where(Trip.id == trip_id, Trip.organization_id == self.organization_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(statement)

    def list_deliveries_for_update(self, trip_id: uuid.UUID) -> Sequence[Delivery]:
        statement = (
            select(Delivery)
            .where(
                Delivery.trip_id == trip_id,
                Delivery.organization_id == self.organization_id,
            )
            .order_by(Delivery.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalars(statement).all()

    def get_delivery(self, delivery_id: uuid.UUID) -> Delivery | None:
        return self.db.scalar(
            select(Delivery).where(
                Delivery.id == delivery_id,
                Delivery.organization_id == self.organization_id,
            )
        )

    def get_delivery_for_update(self, delivery_id: uuid.UUID) -> Delivery | None:
        statement = (
            select(Delivery)
            .where(
                Delivery.id == delivery_id,
                Delivery.organization_id == self.organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(statement)

    def get_by_load_plan_id(self, load_plan_id: uuid.UUID) -> Trip | None:
        statement = select(Trip).where(
            Trip.load_plan_id == load_plan_id,
            Trip.organization_id == self.organization_id,
        )
        return self.db.scalar(statement)

    def assigned_order_ids(
        self,
        order_ids: Sequence[uuid.UUID],
        *,
        allowed_other_part_ids: Sequence[uuid.UUID] = (),
    ) -> frozenset[uuid.UUID]:
        identifiers = tuple(order_ids)
        if not identifiers:
            return frozenset()
        statement = select(Delivery.order_id).where(
            Delivery.organization_id == self.organization_id,
            Delivery.order_id.in_(identifiers),
            Delivery.status != "CANCELED",
        )
        if allowed_other_part_ids:
            statement = statement.where(
                Delivery.distribution_part_id.is_(None)
                | Delivery.distribution_part_id.not_in(allowed_other_part_ids)
            )
        return frozenset(self.db.scalars(statement).all())

    def delivered_part_ids(self, order_id: uuid.UUID) -> frozenset[uuid.UUID]:
        # Scalar query after the Order lock: never reuse stale ORM leg snapshots.
        return frozenset(
            self.db.scalars(
                select(Delivery.distribution_part_id).where(
                    Delivery.organization_id == self.organization_id,
                    Delivery.order_id == order_id,
                    Delivery.distribution_part_id.is_not(None),
                    Delivery.status == "DELIVERED",
                )
            ).all()
        )

    def add(self, trip: Trip) -> Trip:
        if trip.organization_id not in (None, self.organization_id):
            raise ValueError("Trip belongs to a different organization.")
        if any(
            delivery.organization_id not in (None, self.organization_id)
            for delivery in trip.deliveries
        ):
            raise ValueError("Delivery belongs to a different organization.")
        trip.organization_id = self.organization_id
        for delivery in trip.deliveries:
            delivery.organization_id = self.organization_id
        self.db.add(trip)
        self.db.flush()
        return trip

    def update_trip(self, trip: Trip) -> Trip:
        if trip.organization_id != self.organization_id:
            raise ValueError("Trip belongs to a different organization.")
        self.db.add(trip)
        self.db.flush()
        return trip

    def update_delivery(self, delivery: Delivery) -> Delivery:
        if delivery.organization_id != self.organization_id:
            raise ValueError("Delivery belongs to a different organization.")
        self.db.add(delivery)
        self.db.flush()
        return delivery

    def list_deliveries(
        self,
        pagination: PaginationParams,
        *,
        driver_id: uuid.UUID | None,
        status: str | None,
        search: str | None = None,
        delivery_id: uuid.UUID | None = None,
    ) -> PageResult[Delivery]:
        filters = [Delivery.organization_id == self.organization_id]
        if driver_id is not None:
            filters.append(Trip.driver_id == driver_id)
        if status is not None:
            filters.append(Delivery.status == status)
        direction = asc if pagination.sort_order == "asc" else desc
        pattern = search_pattern(search)
        if pattern is not None:
            filters.append(
                or_(
                    cast(Delivery.id, String).ilike(pattern, escape="\\"),
                    cast(Delivery.order_id, String).ilike(pattern, escape="\\"),
                )
            )
        if delivery_id is not None:
            filters.append(Delivery.id == delivery_id)
        scope = (
            select(Delivery)
            .join(
                Trip,
                and_(
                    Trip.id == Delivery.trip_id,
                    Trip.organization_id == Delivery.organization_id,
                ),
            )
            .where(*filters)
        )
        total = self.db.scalar(scope.with_only_columns(func.count(Delivery.id))) or 0
        deliveries = self.db.scalars(
            scope.order_by(direction(Trip.created_at), direction(Delivery.id))
            .offset(pagination.offset)
            .limit(pagination.page_size)
        ).all()
        return PageResult.create(deliveries, pagination, total)

    def _trip_ids(self) -> Select[tuple[uuid.UUID]]:
        return select(Trip.id).where(Trip.organization_id == self.organization_id)
