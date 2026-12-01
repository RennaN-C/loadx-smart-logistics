import uuid
from collections.abc import Generator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.observability import request_id_context
from app.core.responses import openapi_error_responses
from app.database.session import get_db
from app.modules.auth.dependencies import get_organization_db, require_roles
from app.modules.auth.sessions import AuthSessionService
from app.modules.auth.totp import IdentityUnavailableError
from app.modules.integration_health.service import IntegrationHealthService
from app.modules.platform.auth import (
    COOKIE,
    PlatformAuthService,
    PlatformPrincipal,
    require_platform_owner,
    set_platform_cookie,
)
from app.modules.platform.repository import PlatformRepository
from app.modules.platform.schemas import (
    InvitationAccept,
    InvitationWrite,
    MembershipWrite,
    OrganizationState,
    OrganizationWrite,
    PlatformLogin,
    PlatformSettingsWrite,
    Reason,
    RegistrationWrite,
    SupportDecision,
    SupportWrite,
    TokenInput,
)
from app.modules.platform.service import PlatformService
from app.modules.users.models import User

router = APIRouter(prefix="/platform", tags=["platform"])
support_router = APIRouter(
    prefix="/support-authorizations", tags=["support-authorizations"]
)
Db = Annotated[Session, Depends(get_db)]
Owner = Annotated[PlatformPrincipal, Depends(require_platform_owner)]


def get_service(db: Db) -> Generator[PlatformService, None, None]:
    try:
        yield PlatformService(db)
    except IntegrityError:
        db.rollback()
        raise ApiError(
            409,
            "PLATFORM_CONFLICT",
            "Registro em conflito. Atualize os dados e tente novamente.",
        ) from None
    except ValidationError:
        db.rollback()
        raise ApiError(
            422, "VALIDATION_ERROR", "Revise os dados e a política de senha."
        ) from None
    except IdentityUnavailableError:
        db.rollback()
        raise ApiError(
            503, "AUTH_IDENTITY_UNAVAILABLE", "Identidade temporariamente indisponível."
        ) from None


Service = Annotated[PlatformService, Depends(get_service)]
Offset = Annotated[int, Query(ge=0, le=100000)]


def source_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/session", responses=openapi_error_responses(401, 403, 422, 429, 503))
def login(data: PlatformLogin, request: Request, response: Response, db: Db) -> dict:
    try:
        user, token = PlatformAuthService(db).login(data, source_ip(request))
    except IdentityUnavailableError:
        raise ApiError(503, "AUTH_IDENTITY_UNAVAILABLE", "MFA indisponível.") from None
    set_platform_cookie(response, token)
    response.headers["X-CSRF-Token"] = AuthSessionService(db).csrf_token_for(token)
    return {"id": user.id, "name": user.name, "role": "PLATFORM_OWNER"}


@router.get("/me", responses=openapi_error_responses(401, 403))
def me(owner: Owner) -> dict:
    return {"id": owner.user.id, "name": owner.user.name, "role": "PLATFORM_OWNER"}


@router.delete("/session", status_code=204, responses=openapi_error_responses(401, 403))
def logout(owner: Owner, response: Response, db: Db) -> None:
    owner.session.revoked_at = PlatformRepository.now()
    PlatformRepository(db).audit(
        owner.user.id,
        "PLATFORM_LOGOUT",
        owner.session.id,
        "Encerramento da sessão global",
    )
    db.commit()
    response.delete_cookie(
        COOKIE,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


@router.get("/dashboard", responses=openapi_error_responses(401, 403))
def dashboard(owner: Owner, service: Service) -> dict:
    return {**service.repo.dashboard(), "test_mode": settings.platform_test_mode}


@router.get(
    "/organizations",
    responses=openapi_error_responses(401, 403, 422, 409, 503),
)
def organizations(owner: Owner, service: Service, offset: Offset = 0) -> list[dict]:
    return service.repo.organizations(offset)


@router.post(
    "/organizations",
    status_code=201,
    responses=openapi_error_responses(401, 403, 422, 409, 503),
)
def create_organization(
    data: OrganizationWrite, owner: Owner, service: Service
) -> dict:
    return service.create_organization(data, owner.user.id)


@router.put(
    "/organizations/{identity}",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def edit_organization(
    identity: uuid.UUID, data: OrganizationWrite, owner: Owner, service: Service
) -> dict:
    return service.edit_organization(identity, data, owner.user.id)


@router.post(
    "/organizations/{identity}/state",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def state(
    identity: uuid.UUID, data: OrganizationState, owner: Owner, service: Service
) -> dict:
    return service.set_state(identity, data, owner.user.id)


@router.get(
    "/organizations/{identity}/memberships",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def memberships(identity: uuid.UUID, owner: Owner, service: Service) -> list[dict]:
    service.organization(identity)
    return service.repo.memberships(identity)


@router.patch(
    "/organizations/{identity}/memberships/{membership_id}",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def update_membership(
    identity: uuid.UUID,
    membership_id: uuid.UUID,
    data: MembershipWrite,
    owner: Owner,
    service: Service,
) -> dict:
    return service.update_membership(identity, membership_id, data, owner.user.id)


@router.get(
    "/organizations/{identity}/invitations",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def invitations(identity: uuid.UUID, owner: Owner, service: Service) -> list[dict]:
    service.organization(identity)
    return service.repo.invitations(identity)


@router.post(
    "/organizations/{identity}/invitations",
    status_code=201,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def invite(
    identity: uuid.UUID, data: InvitationWrite, owner: Owner, service: Service
) -> dict:
    return service.invite(identity, data, owner.user.id)


@router.post(
    "/invitations/{identity}/revoke",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def revoke_invitation(
    identity: uuid.UUID, data: Reason, owner: Owner, service: Service
) -> dict:
    return service.revoke_invitation(identity, owner.user.id, data.reason)


@router.post(
    "/public/invitations/accept",
    responses=openapi_error_responses(400, 401, 403, 409, 422, 429, 503),
)
def accept(data: InvitationAccept, request: Request, service: Service) -> dict:
    return service.accept_invitation(data, source_ip(request))


@router.get("/public/status", responses=openapi_error_responses(409, 422, 503))
def public_status(service: Service) -> dict:
    values = service.repo.settings()
    return {
        "registration_open": False,
        "support_contact": values.get("support_contact", ""),
    }


@router.post(
    "/public/registrations",
    status_code=202,
    responses=openapi_error_responses(409, 422, 429, 503),
)
def register(data: RegistrationWrite, service: Service) -> dict:
    raise ApiError(
        409,
        "REGISTRATION_CLOSED",
        "O cadastro de empresas é feito pela administração do LoadX.",
    )


@router.post(
    "/public/registrations/verify",
    responses=openapi_error_responses(400, 409, 422, 429, 503),
)
def verify(data: TokenInput, request: Request, service: Service) -> dict:
    return service.verify_contact(data.token.get_secret_value(), source_ip(request))


@router.get(
    "/registrations",
    responses=openapi_error_responses(401, 403, 409, 422, 503),
)
def registrations(owner: Owner, service: Service) -> list[dict]:
    return service.repo.requests()


@router.post(
    "/registrations/{identity}/verification",
    responses=openapi_error_responses(401, 403, 409, 422, 503),
)
def verification(
    identity: uuid.UUID, data: Reason, owner: Owner, service: Service
) -> dict:
    return service.issue_verification(identity, owner.user.id, data.reason)


@router.post(
    "/registrations/{identity}/decision",
    responses=openapi_error_responses(401, 403, 409, 422, 503),
)
def decision(
    identity: uuid.UUID, data: Reason, approve: bool, owner: Owner, service: Service
) -> dict:
    return service.decide_registration(identity, approve, owner.user.id, data.reason)


@router.get("/audit", responses=openapi_error_responses(401, 403, 409, 422, 503))
def audit(owner: Owner, service: Service, offset: Offset = 0) -> list[dict]:
    return service.repo.audit_entries(offset)


@router.get("/settings", responses=openapi_error_responses(401, 403, 409, 422, 503))
def read_settings(owner: Owner, service: Service) -> dict:
    return service.repo.settings()


@router.put("/settings", responses=openapi_error_responses(401, 403, 409, 422, 503))
def write_settings(data: PlatformSettingsWrite, owner: Owner, service: Service) -> dict:
    return service.update_settings(data, owner.user.id)


@router.get("/health", responses=openapi_error_responses(401, 403, 409, 422, 503))
async def health(request: Request, owner: Owner, service: Service) -> dict:
    config = request.app.state.integration_health_settings
    report = await IntegrationHealthService(
        request.app.state.readiness_checker,
        ai_provider=config.ai_provider,
        ai_configured=bool(config.groq_api_key),
        webhook_configured=request.app.state.inbound_webhook is not None,
        sources=request.app.state.integration_health_sources,
    ).report(
        uuid.UUID(request_id_context.get())
        if request_id_context.get()
        else uuid.uuid4()
    )
    service.record_health_diagnostic(report.correlation_id, owner.user.id)
    return report.model_dump()


@router.get("/queue", responses=openapi_error_responses(401, 403, 409, 422, 503))
def queue(owner: Owner, service: Service, offset: Offset = 0) -> list[dict]:
    return service.technical_queue(offset, owner.user.id)


@router.get(
    "/support-requests",
    responses=openapi_error_responses(401, 403, 409, 422, 503),
)
def support_requests(owner: Owner, service: Service) -> list[dict]:
    return service.repo.support_requests()


@router.post(
    "/support-requests",
    status_code=201,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def support_request(data: SupportWrite, owner: Owner, service: Service) -> dict:
    return service.request_support(data, owner.user.id)


@router.post(
    "/support-requests/{identity}/execute",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def execute_support(identity: uuid.UUID, owner: Owner, service: Service) -> dict:
    return service.execute_support(identity, owner.user.id)


TenantDb = Annotated[Session, Depends(get_organization_db)]
TenantAdmin = Annotated[User, Depends(require_roles("ADMIN"))]


@support_router.get("", responses=openapi_error_responses(401, 403))
def tenant_support(db: TenantDb, admin: TenantAdmin) -> list[dict]:
    return PlatformRepository(db).support_requests(admin.organization_id)


@support_router.post(
    "/{identity}/decision",
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def tenant_decision(
    identity: uuid.UUID, data: SupportDecision, db: TenantDb, admin: TenantAdmin
) -> dict:
    return PlatformService(db).decide_support(
        identity, admin.organization_id, admin.id, data.approve
    )


invitation_router = APIRouter(
    prefix="/organization-invitations", tags=["organization-invitations"]
)


@invitation_router.get("", responses=openapi_error_responses(401, 403))
def company_invitations(db: TenantDb, admin: TenantAdmin) -> list[dict]:
    return PlatformRepository(db).invitations(admin.organization_id)


@invitation_router.post(
    "",
    status_code=201,
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def company_invite(data: InvitationWrite, db: TenantDb, admin: TenantAdmin) -> dict:
    raise ApiError(
        403,
        "INVITATION_PLATFORM_ONLY",
        "A emissão de convites é feita pela administração do LoadX.",
    )


@invitation_router.post(
    "/{identity}/revoke",
    responses=openapi_error_responses(401, 403, 404, 409, 422, 503),
)
def company_revoke(
    identity: uuid.UUID,
    data: Reason,
    db: TenantDb,
    admin: TenantAdmin,
    service: Service,
) -> dict:
    row = service.repo.invitation(identity)
    if row is None or row.organization_id != admin.organization_id:
        raise ApiError(
            404, "INVITATION_NOT_FOUND", "Convite não encontrado nesta empresa."
        )
    return service.revoke_invitation(identity, admin.id, data.reason)
