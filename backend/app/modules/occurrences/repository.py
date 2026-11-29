import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.modules.occurrences.models import Occurrence
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID


class OccurrenceRepository:
    def __init__(
        self, db: Session, organization_id: uuid.UUID = LEGACY_ORGANIZATION_ID
    ) -> None:
        self.db = db
        self.organization_id = organization_id

    def get(self, occurrence_id: uuid.UUID) -> Occurrence | None:
        return self.db.scalar(
            select(Occurrence).where(
                Occurrence.id == occurrence_id,
                Occurrence.organization_id == self.organization_id,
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
