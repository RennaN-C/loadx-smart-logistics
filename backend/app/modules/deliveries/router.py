import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.pagination import PageResponse, Pagination, to_page_response
from app.core.responses import error_response, openapi_error_responses
from app.integrations.whatsapp import WhatsAppProvider, get_whatsapp_provider
from app.modules.access_profiles.catalog import Permission
from app.modules.auth.dependencies import (
    get_current_session,
    get_organization_db,
    require_any_permission,
)
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.deliveries.models import Delivery, Trip
from app.modules.deliveries.schemas import (
    DeliveryRead,
    DeliveryReceiptCreate,
    DeliveryReceiptRead,
    DeliveryStatusChange,
    TripCreate,
    TripListRead,
    TripRead,
    TripStatusChange,
)
from app.modules.deliveries.service import (
    DeliveryNotFoundError,
    DeliveryOperationalExceptionPendingError,
    DeliveryReceiptHistoryInvalidError,
    DeliveryReceiptNotAvailableError,
    DeliveryStatusTransitionNotAllowedError,
    DeliveryTripNotInRouteError,
    TripAccessForbiddenError,
    TripDeliveriesNotFinishedError,
    TripDeliverySequenceConflictError,
    TripDriverInactiveError,
    TripDriverNotFoundError,
    TripLoadingNotFinishedError,
    TripLoadPlanAlreadyAssignedError,
    TripLoadPlanNotApprovedError,
    TripLoadPlanNotFoundError,
    TripNotFoundError,
    TripOrderAlreadyAssignedError,
    TripOrderNotEligibleError,
    TripService,
    TripStatusTransitionNotAllowedError,
)
from app.modules.drivers.service import DriverOperationConflictError
from app.modules.notifications.service import OperationalNotificationService
from app.modules.trucks.service import TruckOperationConflictError
from app.modules.users.models import User

router = APIRouter(tags=["trips"])
ManagerUser = Annotated[User, Depends(require_any_permission("loadx.trips.manage"))]
TripReader = Annotated[
    User, Depends(require_any_permission("loadx.trips.read", Permission.TRIPS_OWN))
]
TripOperator = Annotated[
    User, Depends(require_any_permission("loadx.trips.manage", Permission.TRIPS_OWN))
]
TRIP_SERVICE_ERRORS = (
    DeliveryNotFoundError,
    DeliveryOperationalExceptionPendingError,
    DeliveryReceiptHistoryInvalidError,
    DeliveryReceiptNotAvailableError,
    DeliveryStatusTransitionNotAllowedError,
    DeliveryTripNotInRouteError,
    TripAccessForbiddenError,
    TripDeliveriesNotFinishedError,
    TripDeliverySequenceConflictError,
    TripDriverInactiveError,
    TripDriverNotFoundError,
    TripLoadingNotFinishedError,
    TripLoadPlanAlreadyAssignedError,
    TripLoadPlanNotApprovedError,
    TripLoadPlanNotFoundError,
    TripNotFoundError,
    TripOrderAlreadyAssignedError,
    TripOrderNotEligibleError,
    TripStatusTransitionNotAllowedError,
    TruckOperationConflictError,
    DriverOperationConflictError,
)


DeliveryOperator = Annotated[
    User,
    Depends(require_any_permission("loadx.deliveries.manage", Permission.TRIPS_OWN)),
]


DeliveryReader = Annotated[
    User, Depends(require_any_permission("loadx.deliveries.read", Permission.TRIPS_OWN))
]


def get_trip_service(
    db: Annotated[Session, Depends(get_organization_db)],
    provider: Annotated[WhatsAppProvider, Depends(get_whatsapp_provider)],
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> TripService:
    try:
        return TripService(
            db,
            organization_id=session.auth_session.active_organization_id,
            notification_service=OperationalNotificationService(provider),
        )
    except TripAccessForbiddenError:
        raise ApiError(
            403, "AUTH_FORBIDDEN", "Organização operacional indisponível."
        ) from None


@router.get(
    "/trips",
    response_model=PageResponse[TripListRead],
    responses=openapi_error_responses(401, 403, 422),
)
def list_trips(
    pagination: Pagination,
    current_user: TripReader,
    service: Annotated[TripService, Depends(get_trip_service)],
    trip_status: Annotated[
        Literal["SCHEDULED", "IN_ROUTE", "INTERRUPTED", "FINISHED", "CANCELED"] | None,
        Query(alias="status"),
    ] = None,
    search: Annotated[str | None, Query(min_length=2, max_length=120)] = None,
) -> PageResponse[TripListRead] | JSONResponse:
    try:
        result = service.list_trips(
            pagination, current_user=current_user, status=trip_status, search=search
        )
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)
    return to_page_response(
        result,
        (
            TripListRead(
                id=item.trip.id,
                load_plan_id=item.trip.load_plan_id,
                driver_id=item.trip.driver_id,
                status=item.trip.status,
                started_at=item.trip.started_at,
                finished_at=item.trip.finished_at,
                created_at=item.trip.created_at,
                delivery_count=item.delivery_count,
            )
            for item in result.items
        ),
    )


@router.post(
    "/trips",
    response_model=TripRead,
    status_code=status.HTTP_201_CREATED,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def create_trip(
    data: TripCreate,
    current_user: ManagerUser,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> Trip | JSONResponse:
    try:
        return service.create_trip(data, changed_by=current_user.id)
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


@router.get(
    "/trips/{trip_id}",
    response_model=TripRead,
    responses=openapi_error_responses(401, 403, 404, 422),
)
def get_trip(
    trip_id: uuid.UUID,
    current_user: TripReader,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> Trip | JSONResponse:
    try:
        return service.get_trip(trip_id, current_user=current_user)
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


@router.patch(
    "/trips/{trip_id}/status",
    response_model=TripRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def change_trip_status(
    trip_id: uuid.UUID,
    data: TripStatusChange,
    current_user: TripOperator,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> Trip | JSONResponse:
    try:
        return service.change_trip_status(
            trip_id,
            data.status,
            current_user=current_user,
        )
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


@router.patch(
    "/deliveries/{delivery_id}/status",
    response_model=DeliveryRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def change_delivery_status(
    delivery_id: uuid.UUID,
    data: DeliveryStatusChange,
    current_user: TripOperator,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> Delivery | JSONResponse:
    try:
        return service.change_delivery_status(
            delivery_id,
            data.status,
            current_user=current_user,
        )
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


@router.post(
    "/deliveries/{delivery_id}/receipt",
    response_model=DeliveryReceiptRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def register_delivery_receipt(
    delivery_id: uuid.UUID,
    data: DeliveryReceiptCreate,
    current_user: DeliveryOperator,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> DeliveryReceiptRead | JSONResponse:
    try:
        return service.register_delivery_receipt(delivery_id, current_user=current_user)
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


@router.get(
    "/deliveries/{delivery_id}/receipt",
    response_model=DeliveryReceiptRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def get_delivery_receipt(
    delivery_id: uuid.UUID,
    current_user: DeliveryReader,
    service: Annotated[TripService, Depends(get_trip_service)],
) -> DeliveryReceiptRead | JSONResponse:
    try:
        return service.get_delivery_receipt(delivery_id, current_user=current_user)
    except TRIP_SERVICE_ERRORS as exc:
        return _trip_error_response(exc)


def _trip_error_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, DeliveryOperationalExceptionPendingError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DELIVERY_EXCEPTION_PENDING",
            "Resolva a ocorrencia antes de concluir a entrega.",
        )
    if isinstance(exc, DeliveryReceiptNotAvailableError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DELIVERY_RECEIPT_NOT_AVAILABLE",
            "O comprovante exige uma entrega concluída.",
        )
    if isinstance(exc, DeliveryReceiptHistoryInvalidError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DELIVERY_RECEIPT_HISTORY_INVALID",
            "A entrega não possui um histórico de conclusão único com responsável.",
        )
    if isinstance(exc, DriverOperationConflictError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DRIVER_OPERATION_CONFLICT",
            "Motorista reservado por outra viagem ativa.",
            [{"field": "driver_id", "value": str(exc.driver_id)}],
        )
    if isinstance(exc, TruckOperationConflictError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRUCK_OPERATION_CONFLICT",
            "O caminhão já está reservado por outra operação ativa.",
            [{"field": "truck_id", "value": str(exc.truck_id)}],
        )
    if isinstance(exc, TripAccessForbiddenError):
        return error_response(
            status.HTTP_403_FORBIDDEN,
            "AUTH_FORBIDDEN",
            "Usuário sem permissão para esta ação.",
        )
    if isinstance(exc, TripNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "TRIP_NOT_FOUND",
            "Viagem não encontrada.",
            [{"field": "id"}],
        )
    if isinstance(exc, DeliveryNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "DELIVERY_NOT_FOUND",
            "Entrega não encontrada.",
            [{"field": "id"}],
        )
    if isinstance(exc, TripLoadPlanNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "TRIP_LOAD_PLAN_NOT_FOUND",
            "Plano de carga da viagem não encontrado.",
            [{"field": "load_plan_id"}],
        )
    if isinstance(exc, TripDriverNotFoundError):
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "TRIP_DRIVER_NOT_FOUND",
            "Motorista da viagem não encontrado.",
            [{"field": "driver_id"}],
        )
    if isinstance(exc, TripLoadPlanNotApprovedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_LOAD_PLAN_NOT_APPROVED",
            "A viagem exige um plano de carga aprovado.",
            [{"field": "load_plan_id"}],
        )
    if isinstance(exc, TripLoadPlanAlreadyAssignedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_LOAD_PLAN_ALREADY_ASSIGNED",
            "O plano de carga já está vinculado a uma viagem.",
            [{"field": "load_plan_id"}],
        )
    if isinstance(exc, TripDriverInactiveError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_DRIVER_INACTIVE",
            "Motorista inativo não pode receber nova viagem.",
            [{"field": "driver_id"}],
        )
    if isinstance(exc, TripOrderAlreadyAssignedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_ORDER_ALREADY_ASSIGNED",
            "Um ou mais pedidos já pertencem a outra viagem.",
            [
                {"field": "order_ids", "value": str(order_id)}
                for order_id in exc.order_ids
            ],
        )
    if isinstance(exc, TripDeliverySequenceConflictError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_DELIVERY_SEQUENCE_CONFLICT",
            "Os itens do pedido devem usar a mesma sequência de entrega.",
            [{"field": "order_id", "value": str(exc.order_id)}],
        )
    if isinstance(exc, TripOrderNotEligibleError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_ORDER_NOT_ELIGIBLE",
            "Os pedidos da viagem não estão no estado operacional esperado.",
        )
    if isinstance(exc, TripLoadingNotFinishedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_LOADING_NOT_FINISHED",
            "A viagem só pode iniciar após a finalização do carregamento.",
        )
    if isinstance(exc, TripDeliveriesNotFinishedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_DELIVERIES_NOT_FINISHED",
            "A viagem só pode terminar após a conclusão de todas as entregas.",
        )
    if isinstance(exc, DeliveryTripNotInRouteError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DELIVERY_TRIP_NOT_IN_ROUTE",
            "A entrega só pode avançar durante uma viagem em rota.",
        )
    if isinstance(exc, TripStatusTransitionNotAllowedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "TRIP_STATUS_TRANSITION_NOT_ALLOWED",
            "A transição de status da viagem não é permitida.",
            [
                {"field": "old_status", "value": exc.current_status},
                {"field": "new_status", "value": exc.requested_status},
            ],
        )
    if isinstance(exc, DeliveryStatusTransitionNotAllowedError):
        return error_response(
            status.HTTP_409_CONFLICT,
            "DELIVERY_STATUS_TRANSITION_NOT_ALLOWED",
            "A transição de status da entrega não é permitida.",
            [
                {"field": "old_status", "value": exc.current_status},
                {"field": "new_status", "value": exc.requested_status},
            ],
        )
    raise exc
