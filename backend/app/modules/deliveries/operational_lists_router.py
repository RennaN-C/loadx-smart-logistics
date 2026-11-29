"""Operational discovery indexes for the OC93 central workspace."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.pagination import PageResponse, Pagination, to_page_response
from app.core.responses import openapi_error_responses
from app.database.session import get_db
from app.modules.access_profiles.catalog import Permission, has_permission
from app.modules.auth.dependencies import (
    get_current_session,
    require_any_permission,
    require_permission,
)
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.deliveries.reference_service import DeliveryReferenceService
from app.modules.deliveries.schemas import DeliveryRead
from app.modules.drivers.service import DriverNotFoundError, DriverService
from app.modules.loading.reference_service import LoadingReferenceService
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.users.models import User

router = APIRouter(tags=["operations"])
Db = Annotated[Session, Depends(get_db)]
LoadingReader = Annotated[User, Depends(require_permission("loadx.loading.read"))]
DeliveryReader = Annotated[
    User, Depends(require_any_permission("loadx.deliveries.read", "loadx.trips.own"))
]
LoadingStatus = Literal["PENDING", "IN_PROGRESS", "FINISHED"]
DeliveryStatus = Literal["PENDING", "IN_DELIVERY", "DELIVERED", "CANCELED"]


class LoadingListRead(BaseModel):
    id: uuid.UUID
    load_plan_id: uuid.UUID
    status: str
    started_at: datetime | None
    finished_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


@router.get(
    "/loading-sessions",
    response_model=PageResponse[LoadingListRead],
    responses=openapi_error_responses(401, 403, 422),
)
def list_loading_sessions(
    pagination: Pagination,
    _current_user: LoadingReader,
    db: Db,
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    status: LoadingStatus | None = None,
) -> PageResponse[LoadingListRead]:
    page = LoadingReferenceService(
        db, session.auth_session.active_organization_id
    ).list_sessions(pagination, status=status)
    return to_page_response(
        page, (LoadingListRead.model_validate(row) for row in page.items)
    )


@router.get(
    "/deliveries",
    response_model=PageResponse[DeliveryRead],
    responses=openapi_error_responses(401, 403, 422),
)
def list_deliveries(
    pagination: Pagination,
    current_user: DeliveryReader,
    db: Db,
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    status: DeliveryStatus | None = None,
) -> PageResponse[DeliveryRead]:
    organization_id = session.auth_session.active_organization_id
    if organization_id != LEGACY_ORGANIZATION_ID:
        raise ApiError(403, "AUTH_FORBIDDEN", "Organização operacional indisponível.")
    if has_permission(current_user, Permission.DELIVERIES_READ):
        driver_id = None
    else:
        driver_id = current_user.driver_id
        if current_user.role != "DRIVER" or driver_id is None:
            raise ApiError(403, "AUTH_FORBIDDEN", "Acesso a entregas negado.")
        try:
            driver = DriverService(db).get_driver(driver_id)
        except DriverNotFoundError:
            raise ApiError(403, "AUTH_FORBIDDEN", "Motorista inexistente.") from None
        if not driver.active:
            raise ApiError(403, "AUTH_FORBIDDEN", "Motorista inativo.")

    page = DeliveryReferenceService(db, organization_id).list_deliveries(
        pagination, driver_id=driver_id, status=status
    )
    return to_page_response(
        page, (DeliveryRead.model_validate(row) for row in page.items)
    )
