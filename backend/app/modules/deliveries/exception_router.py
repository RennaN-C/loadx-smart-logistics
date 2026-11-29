"""Append-only OC94 delivery exception endpoint."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.responses import openapi_error_responses
from app.database.session import get_db
from app.modules.auth.dependencies import (
    get_current_session,
    require_any_permission,
    require_permission,
)
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.deliveries.cancellation_preflight import (
    TripCancellationPreflight,
    TripCancellationPreflightService,
)
from app.modules.deliveries.cancellation_service import (
    TripCancellationRead,
    TripCancellationRequest,
    TripCancellationService,
)
from app.modules.deliveries.exception_schemas import (
    DeliveryExceptionCreate,
    DeliveryExceptionRead,
)
from app.modules.deliveries.exception_service import DeliveryExceptionService
from app.modules.deliveries.interruption_service import (
    TripInterruptionRead,
    TripInterruptionRequest,
    TripInterruptionService,
)
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.users.models import User

router = APIRouter(tags=["deliveries"])
Reader = Annotated[
    User, Depends(require_any_permission("loadx.deliveries.read", "loadx.trips.own"))
]
Operator = Annotated[
    User, Depends(require_any_permission("loadx.deliveries.manage", "loadx.trips.own"))
]
Db = Annotated[Session, Depends(get_db)]
Manager = Annotated[User, Depends(require_permission("loadx.trips.manage"))]


def get_operational_organization(
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> uuid.UUID:
    organization_id = session.auth_session.active_organization_id
    if organization_id != LEGACY_ORGANIZATION_ID:
        raise ApiError(403, "AUTH_FORBIDDEN", "Organização operacional indisponível.")
    return organization_id


Organization = Annotated[uuid.UUID, Depends(get_operational_organization)]


@router.get(
    "/deliveries/{delivery_id}/exceptions",
    response_model=list[DeliveryExceptionRead],
    responses=openapi_error_responses(401, 403, 404, 422),
)
def list_delivery_exceptions(
    delivery_id: uuid.UUID, current_user: Reader, db: Db, organization_id: Organization
) -> list[DeliveryExceptionRead]:
    return DeliveryExceptionService(db, organization_id).list_for_delivery(
        delivery_id, current_user=current_user
    )


@router.post(
    "/deliveries/{delivery_id}/exceptions",
    response_model=DeliveryExceptionRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def record_delivery_exception(
    delivery_id: uuid.UUID,
    data: DeliveryExceptionCreate,
    response: Response,
    current_user: Operator,
    db: Db,
    organization_id: Organization,
) -> DeliveryExceptionRead:
    result, created = DeliveryExceptionService(db, organization_id).register(
        delivery_id, data, current_user=current_user
    )
    response.status_code = 201 if created else 200
    return result


@router.get(
    "/trips/{trip_id}/cancellation-preflight",
    response_model=TripCancellationPreflight,
    responses=openapi_error_responses(401, 403, 404, 422),
)
def trip_cancellation_preflight(
    trip_id: uuid.UUID, current_user: Manager, db: Db, organization_id: Organization
) -> TripCancellationPreflight:
    """Eligibility only. It never cancels a trip or releases reservations."""
    return TripCancellationPreflightService(db, organization_id).assess(
        trip_id, current_user=current_user
    )


@router.post(
    "/trips/{trip_id}/cancellation",
    response_model=TripCancellationRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 500),
)
def cancel_scheduled_trip(
    trip_id: uuid.UUID,
    data: TripCancellationRequest,
    current_user: Manager,
    db: Db,
    organization_id: Organization,
) -> TripCancellationRead:
    """Cancel atomically after revalidating the current physical state."""
    return TripCancellationService(db, organization_id).cancel(
        trip_id, data, current_user=current_user
    )


@router.get(
    "/trips/{trip_id}/interruptions",
    response_model=list[TripInterruptionRead],
    responses=openapi_error_responses(401, 403, 404, 422, 500),
)
def get_trip_interruptions(
    trip_id: uuid.UUID, current_user: Manager, db: Db, organization_id: Organization
) -> list[TripInterruptionRead]:
    return TripInterruptionService(db, organization_id).history_for(
        trip_id, user=current_user
    )


@router.post(
    "/trips/{trip_id}/interruptions",
    response_model=TripInterruptionRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 500),
)
def interrupt_trip(
    trip_id: uuid.UUID,
    data: TripInterruptionRequest,
    current_user: Manager,
    db: Db,
    organization_id: Organization,
) -> TripInterruptionRead:
    return TripInterruptionService(db, organization_id).transition(
        trip_id, data, user=current_user, action="INTERRUPTED"
    )


@router.post(
    "/trips/{trip_id}/resumptions",
    response_model=TripInterruptionRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 500),
)
def resume_trip(
    trip_id: uuid.UUID,
    data: TripInterruptionRequest,
    current_user: Manager,
    db: Db,
    organization_id: Organization,
) -> TripInterruptionRead:
    return TripInterruptionService(db, organization_id).transition(
        trip_id, data, user=current_user, action="RESUMED"
    )
