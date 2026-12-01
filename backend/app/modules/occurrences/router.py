import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.responses import error_response, openapi_error_responses
from app.integrations.whatsapp import WhatsAppProvider, get_whatsapp_provider
from app.modules.auth.dependencies import (
    get_current_session,
    get_organization_db,
    require_any_permission,
)
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.deliveries.service import TripAccessForbiddenError, TripNotFoundError
from app.modules.notifications.service import OperationalNotificationService
from app.modules.occurrences.models import Occurrence
from app.modules.occurrences.schemas import OccurrenceCreate, OccurrenceRead
from app.modules.occurrences.service import (
    OccurrenceAccessForbiddenError,
    OccurrenceDeliveryNotFoundError,
    OccurrenceDeliveryTripMismatchError,
    OccurrenceNotFoundError,
    OccurrenceService,
    OccurrenceTripNotFoundError,
)
from app.modules.users.models import User

router = APIRouter(tags=["occurrences"])
OccurrenceOperator = Annotated[
    User, Depends(require_any_permission("loadx.occurrences.manage", "loadx.trips.own"))
]
OccurrenceReader = Annotated[
    User, Depends(require_any_permission("loadx.occurrences.read", "loadx.trips.own"))
]
OCCURRENCE_SERVICE_ERRORS = (
    OccurrenceAccessForbiddenError,
    OccurrenceDeliveryNotFoundError,
    OccurrenceDeliveryTripMismatchError,
    OccurrenceTripNotFoundError,
)


def get_occurrence_service(
    db: Annotated[Session, Depends(get_organization_db)],
    provider: Annotated[WhatsAppProvider, Depends(get_whatsapp_provider)],
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> OccurrenceService:
    organization_id = session.auth_session.active_organization_id
    return OccurrenceService(
        db,
        organization_id=organization_id,
        notification_service=OperationalNotificationService(provider),
    )


@router.post(
    "/occurrences",
    response_model=OccurrenceRead,
    status_code=status.HTTP_201_CREATED,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def create_occurrence(
    data: OccurrenceCreate,
    current_user: OccurrenceOperator,
    service: Annotated[OccurrenceService, Depends(get_occurrence_service)],
) -> Occurrence | JSONResponse:
    try:
        return service.register_occurrence(data, current_user=current_user)
    except OCCURRENCE_SERVICE_ERRORS as exc:
        return _occurrence_error_response(exc)


@router.get(
    "/trips/{trip_id}/occurrences",
    response_model=list[OccurrenceRead],
    responses=openapi_error_responses(401, 403, 404, 422),
)
def list_trip_occurrences(
    trip_id: uuid.UUID,
    current_user: OccurrenceReader,
    service: Annotated[OccurrenceService, Depends(get_occurrence_service)],
) -> list[Occurrence] | JSONResponse:
    try:
        return service.list_trip_occurrences(trip_id, current_user=current_user)
    except OCCURRENCE_SERVICE_ERRORS as exc:
        return _occurrence_error_response(exc)


@router.get(
    "/occurrences/{occurrence_id}",
    response_model=OccurrenceRead,
    responses=openapi_error_responses(401, 403, 404, 422),
)
def get_occurrence(
    occurrence_id: uuid.UUID,
    current_user: OccurrenceReader,
    service: Annotated[OccurrenceService, Depends(get_occurrence_service)],
) -> Occurrence | JSONResponse:
    try:
        return service.get_occurrence_for_access(
            occurrence_id, current_user=current_user
        )
    except (OccurrenceNotFoundError, TripNotFoundError, TripAccessForbiddenError):
        return error_response(
            404, "OCCURRENCE_NOT_FOUND", "Ocorrência não encontrada."
        )


def _occurrence_error_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, OccurrenceAccessForbiddenError):
        return error_response(
            status.HTTP_403_FORBIDDEN,
            "AUTH_FORBIDDEN",
            "Usuário sem permissão para esta ação.",
        )
    if isinstance(exc, OccurrenceTripNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "TRIP_NOT_FOUND",
            "Viagem não encontrada.",
            [{"field": "trip_id"}],
        )
    if isinstance(exc, OccurrenceDeliveryNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "DELIVERY_NOT_FOUND",
            "Entrega não encontrada.",
            [{"field": "delivery_id"}],
        )
    if isinstance(exc, OccurrenceDeliveryTripMismatchError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "OCCURRENCE_DELIVERY_TRIP_MISMATCH",
            "A entrega não pertence à viagem informada.",
        )
    raise exc
