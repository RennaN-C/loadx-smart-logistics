import uuid
from collections.abc import Sequence

from sqlalchemy import and_, asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.pagination import PageResult, PaginationParams
from app.database.tenancy import organization_id_for
from app.modules.deliveries.models import Trip
from app.modules.load_planning.models import LoadPlan
from app.modules.loading.models import LoadingSession
from app.modules.trucks.models import Truck
from app.shared.search import search_pattern


class TruckRepository:
    def __init__(self, db: Session, organization_id: uuid.UUID | None = None) -> None:
        self.db = db
        self.organization_id = organization_id_for(db, organization_id)
        organization_id = self.organization_id

    def list(
        self,
        pagination: PaginationParams,
        *,
        active: bool | None = None,
        search: str | None = None,
    ) -> PageResult[Truck]:
        direction = asc if pagination.sort_order == "asc" else desc
        filters = [Truck.organization_id == self.organization_id]
        if active is not None:
            filters.append(Truck.active.is_(active))
        pattern = search_pattern(search)
        if pattern is not None:
            filters.append(
                or_(
                    Truck.plate.ilike(pattern, escape="\\"),
                    Truck.model.ilike(pattern, escape="\\"),
                )
            )
        total = (
            self.db.scalar(select(func.count()).select_from(Truck).where(*filters)) or 0
        )
        statement = (
            select(Truck)
            .where(*filters)
            .order_by(direction(Truck.created_at), direction(Truck.id))
            .offset(pagination.offset)
            .limit(pagination.page_size)
        )
        return PageResult.create(
            self.db.scalars(statement).all(),
            pagination,
            total,
        )

    def list_all(self) -> Sequence[Truck]:
        statement = (
            select(Truck)
            .where(Truck.organization_id == self.organization_id)
            .order_by(Truck.id.asc())
        )
        return self.db.scalars(statement).all()

    def get(self, truck_id: uuid.UUID) -> Truck | None:
        return self.db.scalar(
            select(Truck).where(
                Truck.id == truck_id,
                Truck.organization_id == self.organization_id,
            )
        )

    def get_many(self, truck_ids: Sequence[uuid.UUID]) -> Sequence[Truck]:
        unique_ids = tuple(sorted(set(truck_ids), key=lambda value: value.int))
        if not unique_ids:
            return ()
        statement = (
            select(Truck)
            .where(
                Truck.id.in_(unique_ids),
                Truck.organization_id == self.organization_id,
            )
            .order_by(Truck.id.asc())
        )
        return self.db.scalars(statement).all()

    def get_for_update(self, truck_id: uuid.UUID) -> Truck | None:
        statement = (
            select(Truck)
            .where(
                Truck.id == truck_id,
                Truck.organization_id == self.organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(statement)

    def has_operation_conflict(
        self, truck_id: uuid.UUID, *, exclude_load_plan_id: uuid.UUID | None = None
    ) -> bool:
        return bool(
            self.conflicted_truck_ids(
                (truck_id,), exclude_load_plan_id=exclude_load_plan_id
            )
        )

    def conflicted_truck_ids(
        self,
        truck_ids: Sequence[uuid.UUID] | None = None,
        *,
        exclude_load_plan_id: uuid.UUID | None = None,
    ) -> frozenset[uuid.UUID]:
        active_operation = or_(
            and_(
                LoadingSession.id.is_not(None),
                or_(
                    Trip.id.is_(None),
                    Trip.status.in_(("SCHEDULED", "IN_ROUTE", "INTERRUPTED")),
                ),
            ),
            Trip.status.in_(("SCHEDULED", "IN_ROUTE", "INTERRUPTED")),
        )

        statement = (
            select(LoadPlan.truck_id)
            .outerjoin(
                LoadingSession,
                LoadingSession.load_plan_id == LoadPlan.id,
            )
            .outerjoin(
                Trip,
                Trip.load_plan_id == LoadPlan.id,
            )
            .where(
                active_operation,
                LoadPlan.truck_id.in_(
                    select(Truck.id).where(
                        Truck.organization_id == self.organization_id
                    )
                ),
            )
        )
        if truck_ids is not None:
            statement = statement.where(LoadPlan.truck_id.in_(truck_ids))
        if exclude_load_plan_id is not None:
            statement = statement.where(LoadPlan.id != exclude_load_plan_id)
        return frozenset(self.db.scalars(statement.distinct()).all())

    def existing_registration_keys(
        self, keys: dict[str, set[str]]
    ) -> dict[str, set[str]]:
        return {
            field: set(
                self.db.scalars(
                    select(getattr(Truck, field)).where(
                        getattr(Truck, field).in_(keys.get(field, set())),
                        Truck.organization_id == self.organization_id,
                    )
                )
            )
            for field in ("plate",)
        }

    def get_by_plate(self, plate: str) -> Truck | None:
        statement = select(Truck).where(
            Truck.plate == plate,
            Truck.organization_id == self.organization_id,
        )
        return self.db.scalar(statement)

    def add(self, truck: Truck) -> Truck:
        self.db.add(truck)
        self.db.flush()
        self.db.refresh(truck)
        return truck

    def update(self, truck: Truck) -> Truck:
        self.db.add(truck)
        self.db.flush()
        self.db.refresh(truck)
        return truck
