from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.responses import openapi_error_responses
from app.database.session import get_db
from app.modules.assistant.schemas import ChatRequest, ChatResponse
from app.modules.assistant.service import AssistantService
from app.modules.auth.dependencies import (
    AUTH_FORBIDDEN_MESSAGE,
    get_current_session,
    require_roles,
)
from app.modules.auth.sessions import ResolvedAuthSession
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.users.models import User

router = APIRouter(prefix="/assistant", tags=["assistant"])


def get_assistant_service(
    db: Annotated[Session, Depends(get_db)],
    session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> AssistantService:
    organization_id = session.auth_session.active_organization_id
    if organization_id != LEGACY_ORGANIZATION_ID:
        raise ApiError(403, "AUTH_FORBIDDEN", AUTH_FORBIDDEN_MESSAGE)
    return AssistantService(db, settings, organization_id=organization_id)


@router.post(
    "/messages",
    responses=openapi_error_responses(401, 403, 404, 422, 429),
)
def chat(
    data: ChatRequest,
    user: Annotated[
        User, Depends(require_roles("ADMIN", "LOGISTICS_MANAGER", "CHECKER"))
    ],
    service: Annotated[AssistantService, Depends(get_assistant_service)],
) -> ChatResponse:
    return service.chat(user, data)
