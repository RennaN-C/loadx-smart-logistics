"""Mandatory record context; never a general tenant or platform audit browser."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.exceptions import ApiError
from app.core.pagination import PageResponse, Pagination, to_page_response
from app.core.responses import openapi_error_responses
from app.modules.status_history.router import (
    AuditEntityType,
    AuditEventType,
    AuditReader,
    get_audit_service,
)
from app.modules.status_history.schemas import AuditEntryRead
from app.modules.status_history.service import AuditInvalidPeriodError, AuditService

router = APIRouter(prefix="/record-history", tags=["record-history"])


@router.get(
    "",
    response_model=PageResponse[AuditEntryRead],
    responses=openapi_error_responses(401, 403, 404, 422),
)
def record_history(
    pagination: Pagination,
    current_user: AuditReader,
    service: Annotated[AuditService, Depends(get_audit_service)],
    entity_type: Annotated[AuditEntityType, Query()],
    entity_id: Annotated[uuid.UUID, Query()],
    actor_id: uuid.UUID | None = None,
    event_type: AuditEventType | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
) -> PageResponse[AuditEntryRead]:
    if (
        entity_type in {"USER", "COMPANY_PROFILE", "ACCESS_PROFILE", "OUTBOX_EVENT"}
        and current_user.role != "ADMIN"
    ):
        raise ApiError(
            403, "AUTH_FORBIDDEN", "Histórico restrito ao administrador da empresa."
        )
    if not service.record_exists(entity_type, entity_id):
        raise ApiError(
            404, "RECORD_NOT_FOUND", "Registro não encontrado nesta empresa."
        )
    try:
        result = service.list_entries(
            pagination,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_id=actor_id,
            event_type=event_type,
            start_at=start_at,
            end_at=end_at,
            exclude_company=current_user.role != "ADMIN",
        )
    except AuditInvalidPeriodError:
        raise ApiError(422, "AUDIT_INVALID_PERIOD", "Período inválido.") from None
    return to_page_response(
        result, (AuditEntryRead.model_validate(row) for row in result.items)
    )
