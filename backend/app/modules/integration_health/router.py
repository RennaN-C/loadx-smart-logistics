import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.observability import request_id_context
from app.core.responses import openapi_error_responses
from app.modules.auth.dependencies import get_current_session, require_permission
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.integration_health.schemas import IntegrationHealthReport
from app.modules.integration_health.service import IntegrationHealthService
from app.modules.users.models import User

router = APIRouter(
    prefix="/integration-health",
    tags=["integration-health"],
    responses=openapi_error_responses(401, 403, 422),
)


def get_service(
    request: Request,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> IntegrationHealthService:
    config = request.app.state.integration_health_settings
    owner = current.organization_context.organization_id
    configured = (
        any(
            item.organization_id == owner
            for item in config.inbound_webhook_integrations
        )
        if config.inbound_webhook_integrations
        else config.inbound_webhook_organization_id == owner
    )
    return IntegrationHealthService(
        request.app.state.readiness_checker,
        ai_provider=request.app.state.integration_health_settings.ai_provider,
        ai_configured=bool(
            request.app.state.integration_health_settings.groq_api_key
            and request.app.state.integration_health_settings.groq_api_key.get_secret_value().strip()
        ),
        webhook_configured=request.app.state.inbound_webhook is not None and configured,
        sources=request.app.state.integration_health_sources,
    )


@router.get("")
async def read_integration_health(
    _admin: Annotated[User, Depends(require_permission("loadx.integrations.read"))],
    service: Annotated[IntegrationHealthService, Depends(get_service)],
) -> IntegrationHealthReport:
    return await service.report(
        uuid.UUID(request_id_context.get())
        if request_id_context.get()
        else uuid.uuid4()
    )
