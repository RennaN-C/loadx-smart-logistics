import uuid

from sqlalchemy import Select, String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.database.tenancy import organization_id_for
from app.modules.occurrences.models import Occurrence
from app.shared.search import search_pattern


class OccurrenceRepository:
    def __init__(self, db: Session, organization_id: uuid.UUID | None = None) -> None:
        self.db = db
        self.organization_id = organization_id_for(db, organization_id)
        organization_id = self.organization_id

    def get(self, occurrence_id: uuid.UUID) -> Occurrence | None:
        return self.db.scalar(
            select(Occurrence).where(
                Occurrence.id == occurrence_id,
                Occurrence.organization_id == self.organization_id,
            )
        )

    def search(
        self,
        term: str,
        limit: int,
        *,
        trip_ids: Select[tuple[uuid.UUID]] | None = None,
    ) -> list[Occurrence]:
        pattern = search_pattern(term)
        if pattern is None:
            return []
        statement = select(Occurrence).where(
            Occurrence.organization_id == self.organization_id,
            or_(
                cast(Occurrence.id, String).ilike(pattern, escape="\\"),
                Occurrence.type.ilike(pattern, escape="\\"),
                Occurrence.description.ilike(pattern, escape="\\"),
            ),
        )
        if trip_ids is not None:
            statement = statement.where(Occurrence.trip_id.in_(trip_ids))
        return list(
            self.db.scalars(
                statement.order_by(
                    Occurrence.created_at.desc(), Occurrence.id.desc()
                ).limit(limit)
            )
        )

    def count_all(self) -> int:
        return (
            self.db.scalar(
                select(func.count())
                .select_from(Occurrence)
                .where(Occurrence.organization_id == self.organization_id)
            )
            or 0
        )

    def add(self, occurrence: Occurrence) -> Occurrence:
        if occurrence.organization_id != self.organization_id:
            raise ValueError("Occurrence belongs to a different organization")
        self.db.add(occurrence)
        self.db.flush()
        self.db.refresh(occurrence)
        return occurrence

    def list_by_trip_id(self, trip_id: uuid.UUID) -> list[Occurrence]:
        statement = (
            select(Occurrence)
            .where(Occurrence.trip_id == trip_id)
            .where(Occurrence.organization_id == self.organization_id)
            .order_by(Occurrence.created_at, Occurrence.id)
        )
        return list(self.db.scalars(statement))

    def ids_for_delivery(
        self, delivery_id: uuid.UUID, trip_id: uuid.UUID
    ) -> Select[tuple[uuid.UUID]]:
        return select(Occurrence.id).where(
            Occurrence.delivery_id == delivery_id,
            Occurrence.trip_id == trip_id,
            Occurrence.organization_id == self.organization_id,
        )
