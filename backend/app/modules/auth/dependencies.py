from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request, status
from fastapi.security import APIKeyCookie
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.http_security import UNSAFE_HTTP_METHODS
from app.database.session import get_db
from app.modules.auth.service import AuthService
from app.modules.auth.sessions import (
    AuthSessionInactiveUserError,
    AuthSessionInvalidError,
    AuthSessionService,
    ResolvedAuthSession,
)
from app.modules.users.models import User
from app.modules.users.schemas import USER_ROLE_VALUES

AUTH_FORBIDDEN_MESSAGE = "Usuário sem permissão para esta ação."
INVALID_SESSION_MESSAGE = "Sessão ausente ou inválida."
CSRF_HEADER_NAME = "X-CSRF-Token"
session_cookie_scheme = APIKeyCookie(
    name=settings.session_cookie_name,
    scheme_name="SessionCookie",
    auto_error=False,
)


def get_auth_service(db: Annotated[Session, Depends(get_db)]) -> AuthService:
    return AuthService(db)


def get_auth_session_service(
    db: Annotated[Session, Depends(get_db)],
) -> AuthSessionService:
    return AuthSessionService(db)


def get_current_session(
    request: Request,
    session_token: Annotated[str | None, Depends(session_cookie_scheme)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> ResolvedAuthSession:
    if session_token is None:
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "AUTH_INVALID_TOKEN",
            INVALID_SESSION_MESSAGE,
        )

    try:
        resolved_session = service.resolve_session(session_token)
    except AuthSessionInvalidError:
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "AUTH_INVALID_TOKEN",
            INVALID_SESSION_MESSAGE,
        ) from None
    except AuthSessionInactiveUserError:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "AUTH_USER_INACTIVE",
            "Usuário inativo.",
        ) from None

    csrf_token = request.headers.get(CSRF_HEADER_NAME)
    if request.method in UNSAFE_HTTP_METHODS and (
        csrf_token is None or not service.validate_csrf_token(session_token, csrf_token)
    ):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "AUTH_CSRF_INVALID",
            "Token CSRF ausente ou inválido.",
        )
    return resolved_session


def get_current_user(
    current_session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    from app.database.tenancy import bind_organization
    from app.modules.access_profiles.service import ProfileService
    from app.modules.organizations.service import OrganizationActor

    context = current_session.organization_context
    bind_organization(db, context.organization_id)
    user = OrganizationActor(current_session.user, context)
    ProfileService(db).resolve(user, lock=True)
    if not user.active:
        raise ApiError(401, "AUTH_INVALID_TOKEN", INVALID_SESSION_MESSAGE)
    return user


def get_organization_db(
    current_session: Annotated[ResolvedAuthSession, Depends(get_current_session)],
    db: Annotated[Session, Depends(get_db)],
) -> Session:
    from app.database.tenancy import bind_organization

    bind_organization(db, current_session.organization_context.organization_id)
    return db


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    roles = frozenset(allowed_roles)
    invalid_roles = roles.difference(USER_ROLE_VALUES)
    if not roles or invalid_roles:
        invalid_values = ", ".join(sorted(invalid_roles))
        message = "At least one valid role is required"
        if invalid_values:
            message = f"Invalid roles: {invalid_values}"
        raise ValueError(message)

    def role_dependency(
        current_user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        if current_user.role not in roles:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "AUTH_FORBIDDEN",
                AUTH_FORBIDDEN_MESSAGE,
            )
        return current_user

    return role_dependency


def require_permission(permission):
    return require_any_permission(permission)


def require_any_permission(*permissions):
    from app.modules.access_profiles.catalog import Permission, has_permission

    codes = tuple(Permission(code) for code in permissions)

    def permission_dependency(
        current_user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        if not any(has_permission(current_user, code) for code in codes):
            raise ApiError(403, "AUTH_FORBIDDEN", AUTH_FORBIDDEN_MESSAGE)
        return current_user

    return permission_dependency
