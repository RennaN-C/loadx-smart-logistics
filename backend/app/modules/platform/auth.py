"""Independent owner sessions: operational cookies never grant global authority."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import APIKeyCookie
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.security_events import SecurityEvent, emit_security_event
from app.database.session import get_db
from app.modules.auth.identity_service import IdentityService
from app.modules.auth.sessions import AuthSessionService
from app.modules.auth.throttling import AuthRateLimitedError
from app.modules.platform.models import PlatformSession
from app.modules.platform.repository import PlatformRepository
from app.modules.platform.schemas import PlatformLogin
from app.modules.users.models import User

COOKIE = "loadx_platform_session"
THROTTLE_PREFIX = "control:"
platform_cookie_scheme = APIKeyCookie(
    name=COOKIE, scheme_name="PlatformSessionCookie", auto_error=False
)


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class PlatformPrincipal:
    user: User
    session: PlatformSession


class PlatformAuthService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = PlatformRepository(db)

    def login(self, data: PlatformLogin, client_ip: str) -> tuple[User, str]:
        identity = IdentityService(self.db)
        try:
            user, factor = identity.verify_account_credentials(
                data.email,
                data.password.get_secret_value(),
                data.code.get_secret_value(),
                client_ip,
                require_mfa=True,
            )
        except AuthRateLimitedError as error:
            raise ApiError(
                429,
                "AUTH_RATE_LIMITED",
                "Muitas tentativas.",
                headers={"Retry-After": str(error.retry_after_seconds)},
            ) from None
        if not self.repo.owner(user.id):
            self.db.rollback()
            identity.throttle.record_failed_login(
                THROTTLE_PREFIX + data.email.lower(), THROTTLE_PREFIX + client_ip
            )
            emit_security_event(
                SecurityEvent.LOGIN_FAILED,
                alert=True,
                user_id=str(user.id),
                authentication_surface="platform",
                reason_code="OWNER_GRANT_REQUIRED",
            )
            raise ApiError(
                403, "PLATFORM_FORBIDDEN", "Acesso exclusivo do proprietário LoadX."
            )
        now = self.repo.now()
        token = secrets.token_urlsafe(32)
        self.repo.add(
            PlatformSession(
                user_id=user.id,
                token_hash=fingerprint(token),
                security_version=factor.security_version,
                password_fingerprint=fingerprint(user.password_hash),
                last_seen_at=now,
                expires_at=now + timedelta(hours=1),
            )
        )
        self.repo.audit(user.id, "PLATFORM_LOGIN", user.id, "Autenticação com MFA")
        self.db.commit()
        identity.emit_committed_security_events()
        identity.throttle.reset_after_success(
            THROTTLE_PREFIX + data.email.lower(), THROTTLE_PREFIX + client_ip
        )
        return user, token

    def resolve(self, token: str | None) -> PlatformPrincipal:
        if not token:
            raise ApiError(401, "PLATFORM_SESSION_INVALID", "Entre no painel LoadX.")
        row = self.repo.session(fingerprint(token))
        now = self.repo.now()
        user = self.repo.account_by_id(row.user_id) if row else None
        factor = self.repo.factor(row.user_id) if row else None
        if (
            not row
            or row.revoked_at
            or row.expires_at <= now
            or row.last_seen_at + timedelta(minutes=15) <= now
            or not user
            or not user.active
            or not self.repo.owner(user.id)
            or not factor
            or not factor.enabled
            or not factor.encrypted_secret
            or factor.security_version != row.security_version
            or fingerprint(user.password_hash) != row.password_fingerprint
        ):
            if row and not row.revoked_at:
                row.revoked_at = now
                self.db.commit()
            raise ApiError(
                401,
                "PLATFORM_SESSION_INVALID",
                "Sessão global ausente, expirada ou revogada.",
            )
        row.last_seen_at = now
        self.db.commit()
        return PlatformPrincipal(user, row)


def require_platform_owner(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    token: Annotated[str | None, Depends(platform_cookie_scheme)],
) -> PlatformPrincipal:
    principal = PlatformAuthService(db).resolve(token)
    csrf = AuthSessionService(db).csrf_token_for(token)
    response.headers["X-CSRF-Token"] = csrf
    response.headers["Cache-Control"] = "no-store"
    if request.method not in {"GET", "HEAD", "OPTIONS"} and (
        not request.headers.get("X-CSRF-Token", "").isascii()
        or not secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), csrf)
    ):
        raise ApiError(403, "AUTH_CSRF_INVALID", "Token CSRF global inválido.")
    return principal


def reject_legacy_technical_access() -> None:
    raise ApiError(
        403,
        "PLATFORM_CONSOLE_REQUIRED",
        "Recurso técnico disponível exclusivamente no painel LoadX.",
    )


def set_platform_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=3600,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
