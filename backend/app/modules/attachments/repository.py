import uuid

from sqlalchemy import asc, desc, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.pagination import PageResult, PaginationParams
from app.modules.attachments.models import RESOURCE_COLUMNS, OperationalAttachment


class AttachmentRepository:
    def __init__(self, db: Session, organization_id: uuid.UUID) -> None:
        self.db = db
        self.organization_id = organization_id

    def claim(
        self, candidate: OperationalAttachment
    ) -> tuple[OperationalAttachment, bool]:
        fields = (
            "id",
            "storage_key",
            "recorded_by",
            "event_id",
            "media_type",
            "size_bytes",
            "sha256",
            "fingerprint",
            *RESOURCE_COLUMNS.values(),
        )
        claimed = self.db.scalar(
            insert(OperationalAttachment)
            .values(
                organization_id=self.organization_id,
                **{field: getattr(candidate, field) for field in fields},
            )
            .on_conflict_do_nothing(
                index_elements=["organization_id", "recorded_by", "event_id"]
            )
            .returning(OperationalAttachment.id)
        )
        row = self.db.scalar(
            select(OperationalAttachment)
            .where(
                OperationalAttachment.organization_id == self.organization_id,
                OperationalAttachment.recorded_by == candidate.recorded_by,
                OperationalAttachment.event_id == candidate.event_id,
            )
            .with_for_update()
        )
        if row is None:
            raise RuntimeError("attachment claim unavailable")
        return row, claimed is not None

    def exists(self, key: uuid.UUID) -> bool:
        return (
            self.db.scalar(
                select(OperationalAttachment.id).where(
                    OperationalAttachment.id == key,
                    OperationalAttachment.organization_id == self.organization_id,
                )
            )
            is not None
        )

    def _scope(self, resource_type: str, resource_id: uuid.UUID):
        return (
            OperationalAttachment.organization_id == self.organization_id,
            getattr(OperationalAttachment, RESOURCE_COLUMNS[resource_type])
            == resource_id,
        )

    def get(
        self, resource_type: str, resource_id: uuid.UUID, key: uuid.UUID
    ) -> OperationalAttachment | None:
        return self.db.scalar(
            select(OperationalAttachment)
            .where(
                OperationalAttachment.id == key,
                *self._scope(resource_type, resource_id),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def list(
        self, resource_type: str, resource_id: uuid.UUID, pagination: PaginationParams
    ) -> PageResult[OperationalAttachment]:
        scope = self._scope(resource_type, resource_id)
        total = (
            self.db.scalar(
                select(func.count()).select_from(OperationalAttachment).where(*scope)
            )
            or 0
        )
        direction = asc if pagination.sort_order == "asc" else desc
        rows = self.db.scalars(
            select(OperationalAttachment)
            .where(*scope)
            .order_by(
                direction(OperationalAttachment.recorded_at),
                direction(OperationalAttachment.id),
            )
            .offset(pagination.offset)
            .limit(pagination.page_size)
        ).all()
        return PageResult.create(rows, pagination, total)
