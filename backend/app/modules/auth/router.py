import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.responses import error_response, openapi_error_responses
from app.modules.auth.account_service import (
    AccountService,
    OwnPasswordInvalidError,
    OwnSessionNotFoundError,
)
from app.modules.auth.dependencies import (
    CSRF_HEADER_NAME,
    INVALID_SESSION_MESSAGE,
    get_auth_service,
    get_auth_session_service,
    get_current_session,
    get_current_user,
    get_organization_db,
)
from app.modules.auth.identity_service import MfaChallengeResult
from app.modules.auth.schemas import (
    AuthLogin,
    MfaChallengeRead,
    OrganizationSessionRead,
    OrganizationSessionSwitch,
    OwnPasswordChange,
    OwnProfileUpdate,
    OwnSessionRead,
)
from app.modules.auth.service import (
    AuthInvalidCredentialsError,
    AuthService,
)
from app.modules.auth.sessions import (
    AuthOrganizationUnavailableError,
    AuthSessionInactiveUserError,
    AuthSessionInvalidError,
    AuthSessionService,
    ResolvedAuthSession,
)
from app.modules.auth.throttling import AuthRateLimitedError
from app.modules.auth.totp import IdentityUnavailableError
from app.modules.users.models import User
from app.modules.users.schemas import UserRead
from app.modules.users.service import UserEmailAlreadyExistsError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/login",
    response_model=UserRead | MfaChallengeRead,
    responses=openapi_error_responses(401, 403, 422, 429, 503),
)
def login(
    request: Request,
    response: Response,
    data: AuthLogin,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> User | MfaChallengeRead | JSONResponse:
    try:
        client_ip = request.client.host if request.client is not None else "unknown"
        result = service.login(
            data,
            client_ip,
            trusted_device_token=request.cookies.get(
                settings.trusted_device_cookie_name
            ),
        )
        if isinstance(result, MfaChallengeResult):
            clear_session_cookie(response)
            return MfaChallengeRead(**result.__dict__)
        set_session_cookie(response, result.session.token, max_age=8 * 60 * 60)
        response.headers[CSRF_HEADER_NAME] = result.session.csrf_token
        return service.user_service.get_organization_actor_for_authorization(
            result.user.id, result.session.auth_session.active_organization_id
        )
    except IdentityUnavailableError:
        return error_response(
            503,
            "AUTH_IDENTITY_UNAVAILABLE",
            "Autenticação indisponível. Contate o suporte.",
        )
    except AuthInvalidCredentialsError:
        return error_response(
            status.HTTP_401_UNAUTHORIZED,
            "AUTH_INVALID_CREDENTIALS",
            "E-mail ou senha inválidos.",
        )
    except AuthRateLimitedError as error:
        return error_response(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "AUTH_RATE_LIMITED",
            "Muitas tentativas de login. Tente novamente mais tarde.",
            headers={"Retry-After": str(error.retry_after_seconds)},
        )


@router.get(
    "/me",
    response_model=UserRead,
    responses=openapi_error_responses(401, 403, 422),
)
def get_me(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    current_session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
) -> User:
    response.headers[CSRF_HEADER_NAME] = current_session.csrf_token
    return current_user


@router.get(
    "/organizations",
    response_model=OrganizationSessionRead,
    responses=openapi_error_responses(401, 403, 422),
)
def list_organizations(
    response: Response,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    sessions: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> OrganizationSessionRead:
    try:
        result = sessions.list_organizations(current)
    except AuthOrganizationUnavailableError:
        raise ApiError(401, "AUTH_INVALID_TOKEN", INVALID_SESSION_MESSAGE) from None
    response.headers["Cache-Control"] = "no-store"
    response.headers[CSRF_HEADER_NAME] = current.csrf_token
    return result


@router.post(
    "/organizations/switch",
    response_model=OrganizationSessionRead,
    responses=openapi_error_responses(401, 403, 422),
)
def switch_organization(
    response: Response,
    data: OrganizationSessionSwitch,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    sessions: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> OrganizationSessionRead:
    try:
        issued, result = sessions.switch_organization(current, data.organization_id)
    except AuthOrganizationUnavailableError:
        raise ApiError(
            403, "AUTH_ORGANIZATION_UNAVAILABLE", "Organização indisponível."
        ) from None
    except AuthSessionInactiveUserError:
        raise ApiError(403, "AUTH_USER_INACTIVE", "Usuário inativo.") from None
    except AuthSessionInvalidError:
        raise ApiError(401, "AUTH_INVALID_TOKEN", INVALID_SESSION_MESSAGE) from None

    remaining = issued.auth_session.absolute_expires_at - datetime.now(UTC)
    set_session_cookie(
        response, issued.token, max_age=max(0, int(remaining.total_seconds()))
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers[CSRF_HEADER_NAME] = issued.csrf_token
    return result


def set_session_cookie(response: Response, token: str, *, max_age: int) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=max_age,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=openapi_error_responses(401, 403, 422),
)
def logout(
    response: Response,
    current_session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    service.auth_sessions.revoke_session(current_session.token)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def get_account_service(
    db: Annotated[Session, Depends(get_organization_db)],
) -> AccountService:
    return AccountService(db)


T = TypeVar("T")


def account_operation(operation: Callable[[], T]) -> T:
    try:
        return operation()
    except IdentityUnavailableError:
        raise ApiError(
            503,
            "AUTH_IDENTITY_UNAVAILABLE",
            "Serviço de identidade indisponível. Contate o suporte.",
        ) from None
    except AuthSessionInvalidError:
        raise ApiError(
            401, "AUTH_INVALID_TOKEN", "Sessão ausente ou inválida."
        ) from None
    except OwnPasswordInvalidError:
        raise ApiError(
            400, "AUTH_CURRENT_PASSWORD_INVALID", "Senha atual incorreta."
        ) from None
    except UserEmailAlreadyExistsError:
        raise ApiError(
            409, "USER_EMAIL_ALREADY_EXISTS", "E-mail já cadastrado."
        ) from None
    except OwnSessionNotFoundError:
        raise ApiError(
            404, "AUTH_SESSION_NOT_FOUND", "Sessão não encontrada."
        ) from None
    except AuthRateLimitedError as error:
        raise ApiError(
            429,
            "AUTH_RATE_LIMITED",
            "Muitas tentativas. Tente novamente mais tarde.",
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from None


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


@router.patch(
    "/me",
    response_model=UserRead,
    responses=openapi_error_responses(400, 401, 403, 409, 422, 429, 503),
)
def update_me(
    request: Request,
    data: OwnProfileUpdate,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> User:
    updated = account_operation(
        lambda: service.update_profile(
            current,
            data,
            client_ip=request.client.host if request.client else "unknown",
        )
    )
    from app.modules.users.service import UserService

    return UserService(service.db).get_organization_actor_for_authorization(
        updated.id, current.auth_session.active_organization_id
    )


@router.post(
    "/me/password",
    status_code=204,
    responses=openapi_error_responses(400, 401, 403, 422, 429),
)
def change_own_password(
    request: Request,
    response: Response,
    data: OwnPasswordChange,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> None:
    client_ip = request.client.host if request.client else "unknown"
    account_operation(lambda: service.change_password(current, data, client_ip))
    clear_session_cookie(response)


@router.get("/me/sessions", responses=openapi_error_responses(401, 403, 422))
def list_own_sessions(
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> list[OwnSessionRead]:
    return service.list_sessions(current)


@router.delete(
    "/me/sessions/{session_id}",
    status_code=204,
    responses=openapi_error_responses(401, 403, 404, 422),
)
def revoke_own_session(
    session_id: uuid.UUID,
    response: Response,
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> None:
    if account_operation(lambda: service.revoke_session(current, session_id)):
        clear_session_cookie(response)


@router.post(
    "/me/sessions/revoke-others",
    status_code=204,
    responses=openapi_error_responses(401, 403, 422),
)
def revoke_other_sessions(
    current: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> None:
    account_operation(lambda: service.revoke_other_sessions(current))
