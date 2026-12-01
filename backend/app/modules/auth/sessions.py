import base64
import hashlib
import hmac
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security_events import SecurityEvent, emit_security_event
from app.modules.auth.identity_repository import IdentityRepository
from app.modules.auth.models import AuthSession, AuthTrustedDevice
from app.modules.auth.organization_policy import requires_mfa
from app.modules.auth.repository import AuthSessionRepository
from app.modules.auth.schemas import (
    OrganizationOptionRead,
    OrganizationSessionRead,
)
from app.modules.organizations.service import (
    OrganizationContextService,
    ResolvedOrganizationContext,
)
from app.modules.users.models import User

SESSION_TOKEN_BYTES = 32
SESSION_IDLE_TIMEOUT = timedelta(minutes=30)
SESSION_ABSOLUTE_TIMEOUT = timedelta(hours=8)


class AuthSessionInvalidError(Exception):
    pass


class AuthTrustedDeviceRequiredError(AuthSessionInvalidError):
    pass


class AuthSessionInactiveUserError(Exception):
    pass


class AuthOrganizationUnavailableError(AuthSessionInvalidError):
    pass


@dataclass(frozen=True)
class IssuedAuthSession:
    token: str
    csrf_token: str
    auth_session: AuthSession


@dataclass(frozen=True)
class ResolvedAuthSession:
    token: str
    csrf_token: str
    auth_session: AuthSession
    user: User
    organization_context: ResolvedOrganizationContext


class AuthSessionService:
    def __init__(
        self,
        db: Session,
        *,
        secret_key: str = settings.secret_key,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.db = db
        self.repository = AuthSessionRepository(db)
        self.organization_contexts = OrganizationContextService(db)
        self.secret_key = secret_key.encode()
        self.now_provider = now_provider or (lambda: datetime.now(UTC))

    def create_session(
        self,
        user_id: uuid.UUID,
        *,
        expected_password_hash: str | None = None,
        password_only: bool = False,
        trusted_device_token: str | None = None,
    ) -> IssuedAuthSession:
        trusted_device = None
        if password_only and expected_password_hash is None:
            raise AuthSessionInvalidError
        user = self.repository.lock_session_user(user_id)
        if user is None or (
            expected_password_hash is not None
            and (not user.active or user.password_hash != expected_password_hash)
        ):
            raise AuthSessionInvalidError
        organization_context = self.organization_contexts.resolve(
            user_id,
            self.organization_contexts.repository.active_organization_id_for_user(
                user_id
            ),
        )
        if organization_context is None:
            raise AuthSessionInvalidError
        if password_only:
            trusted_device = self._validate_login_factor(user, trusted_device_token)

        now = self.now_provider()
        issued = self._stage_session(
            user_id,
            organization_context.organization_id,
            now,
            now + SESSION_ABSOLUTE_TIMEOUT,
        )
        self._commit_issued_session(issued)
        if trusted_device is not None:
            emit_security_event(
                SecurityEvent.TRUSTED_DEVICE_USED,
                user_id=str(user_id),
                device_id=str(trusted_device.id),
            )
        return issued

    def _stage_session(
        self,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
        now: datetime,
        absolute_expires_at: datetime,
    ) -> IssuedAuthSession:
        context = self.organization_contexts.resolve(user_id, organization_id)
        if context is None:
            raise AuthSessionInvalidError
        token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
        auth_session = self.repository.add(
            AuthSession(
                user_id=user_id,
                active_organization_id=organization_id,
                authorization_organization_id=context.organization_id,
                authorization_role=context.role,
                authorization_profile_id=context.custom_profile_id,
                authorization_driver_id=context.driver_id,
                token_hash=self.hash_token(token),
                created_at=now,
                last_seen_at=now,
                idle_expires_at=min(now + SESSION_IDLE_TIMEOUT, absolute_expires_at),
                absolute_expires_at=absolute_expires_at,
            )
        )
        return IssuedAuthSession(
            token=token,
            csrf_token=self.csrf_token_for(token),
            auth_session=auth_session,
        )

    def _commit_issued_session(self, issued: IssuedAuthSession) -> None:
        self.db.commit()
        self.db.refresh(issued.auth_session)
        emit_security_event(
            SecurityEvent.SESSION_CREATED,
            session_id=str(issued.auth_session.id),
            user_id=str(issued.auth_session.user_id),
        )

    def _validate_login_factor(
        self, user: User, token: str | None
    ) -> AuthTrustedDevice | None:
        from app.modules.auth.trusted_device_service import TrustedDeviceService

        factor = IdentityRepository(self.db).find_factor(user.id, for_update=True)
        if not requires_mfa(self.db, user) and not (factor and factor.enabled):
            return None
        device = TrustedDeviceService(
            self.db, now_provider=self.now_provider
        ).stage_authorize(user, factor, token)
        if device is None:
            raise AuthTrustedDeviceRequiredError
        return device

    def _lock_valid_session(
        self, token: str
    ) -> tuple[AuthSession, User, ResolvedOrganizationContext, datetime]:
        result = self.repository.get_with_user_for_update(self.hash_token(token))
        if result is None:
            raise AuthSessionInvalidError

        auth_session, user = result
        now = self.now_provider()
        if auth_session.revoked_at is not None or self._is_expired(auth_session, now):
            if auth_session.revoked_at is None:
                self.repository.revoke(auth_session, now)
                self.db.commit()
                emit_security_event(
                    SecurityEvent.SESSION_EXPIRED,
                    session_id=str(auth_session.id),
                    user_id=str(auth_session.user_id),
                )
            raise AuthSessionInvalidError
        if not user.active:
            self.revoke_all_for_user(user.id)
            raise AuthSessionInactiveUserError
        organization_context = self.organization_contexts.resolve(
            user.id, auth_session.active_organization_id
        )
        if organization_context is None or (
            auth_session.authorization_organization_id,
            auth_session.authorization_role,
            auth_session.authorization_profile_id,
            auth_session.authorization_driver_id,
        ) != (
            organization_context.organization_id,
            organization_context.role,
            organization_context.custom_profile_id,
            organization_context.driver_id,
        ):
            self.repository.revoke(auth_session, now)
            self.db.commit()
            emit_security_event(
                SecurityEvent.SESSION_REVOKED,
                session_id=str(auth_session.id),
                user_id=str(auth_session.user_id),
            )
            raise AuthSessionInvalidError

        return auth_session, user, organization_context, now

    def resolve_session(self, token: str) -> ResolvedAuthSession:
        auth_session, user, organization_context, now = self._lock_valid_session(token)
        auth_session.last_seen_at = now
        auth_session.idle_expires_at = min(
            now + SESSION_IDLE_TIMEOUT,
            self._as_utc(auth_session.absolute_expires_at),
        )
        self.db.add(auth_session)
        self.db.commit()
        self.db.refresh(auth_session)
        return ResolvedAuthSession(
            token=token,
            csrf_token=self.csrf_token_for(token),
            auth_session=auth_session,
            user=user,
            organization_context=organization_context,
        )

    def replace_organization_context(
        self, token: str, csrf_token: str, organization_id: uuid.UUID
    ) -> IssuedAuthSession:
        """Replace the caller's session atomically within the enabled organizations."""
        if not self.validate_csrf_token(token, csrf_token):
            raise AuthSessionInvalidError

        previous, user, current, now = self._lock_valid_session(token)
        # Reuse the freshly validated context for the same organization. A different
        # target must go through the server's enabled-organization policy.
        target = (
            current
            if organization_id == current.organization_id
            else self.organization_contexts.resolve(user.id, organization_id)
        )
        if target is None:
            self.db.rollback()
            raise AuthOrganizationUnavailableError

        previous_id = previous.id
        user_id = user.id
        try:
            self.repository.revoke(previous, now)
            issued = self._stage_session(
                user_id,
                target.organization_id,
                now,
                self._as_utc(previous.absolute_expires_at),
            )
            self._commit_issued_session(issued)
        except Exception:
            self.db.rollback()
            raise
        emit_security_event(
            SecurityEvent.SESSION_REVOKED,
            session_id=str(previous_id),
            user_id=str(user_id),
        )
        return issued

    def list_organizations(
        self, current: ResolvedAuthSession
    ) -> OrganizationSessionRead:
        return self._organization_options(
            current.organization_context.user_id,
            current.organization_context.organization_id,
        )

    def switch_organization(
        self, current: ResolvedAuthSession, organization_id: uuid.UUID
    ) -> tuple[IssuedAuthSession, OrganizationSessionRead]:
        options = self._organization_options(
            current.organization_context.user_id, organization_id
        )
        issued = self.replace_organization_context(
            current.token, current.csrf_token, organization_id
        )
        return issued, options

    def _organization_options(
        self, user_id: uuid.UUID, organization_id: uuid.UUID
    ) -> OrganizationSessionRead:
        available = self.organization_contexts.list_available(user_id)
        if not any(item.id == organization_id for item in available):
            raise AuthOrganizationUnavailableError
        return OrganizationSessionRead(
            active_organization_id=organization_id,
            organizations=[
                OrganizationOptionRead.model_validate(item) for item in available
            ],
        )

    def revoke_session(self, token: str) -> None:
        auth_session = self.repository.get_for_update(self.hash_token(token))
        if auth_session is not None and auth_session.revoked_at is None:
            self.repository.revoke(auth_session, self.now_provider())
        self.db.commit()
        if auth_session is not None:
            emit_security_event(
                SecurityEvent.SESSION_REVOKED,
                session_id=str(auth_session.id),
                user_id=str(auth_session.user_id),
            )

    def revoke_all_for_user(self, user_id: uuid.UUID) -> int:
        revoked_count = self.stage_revoke_all_for_user(user_id)
        self.db.commit()
        emit_security_event(
            SecurityEvent.USER_SESSIONS_REVOKED,
            user_id=str(user_id),
            revoked_count=revoked_count,
        )
        return revoked_count

    def stage_revoke_all_for_users(self, user_ids: list[uuid.UUID]) -> int:
        for user_id in user_ids:
            self.stage_invalidate_access_credentials(user_id)
        sessions = self.repository.list_active_for_users_for_update(user_ids)
        revoked_at = self.now_provider()
        for auth_session in sessions:
            self.repository.revoke(auth_session, revoked_at)
        self.db.flush()
        return len(sessions)

    def stage_revoke_all_for_user(self, user_id: uuid.UUID) -> int:
        self.stage_invalidate_access_credentials(user_id)
        active_sessions = self.repository.list_active_for_user_for_update(user_id)
        revoked_at = self.now_provider()
        for auth_session in active_sessions:
            self.repository.revoke(auth_session, revoked_at)
        return len(active_sessions)

    def stage_invalidate_access_credentials(self, user_id: uuid.UUID) -> None:
        """Invalidates pending identity challenges within the caller transaction."""
        identity = IdentityRepository(self.db)
        identity.invalidate_challenges(user_id, self.now_provider())
        identity.invalidate_resets(user_id, self.now_provider())
        self.stage_revoke_trusted_devices(user_id)

    def stage_revoke_trusted_devices(self, user_id: uuid.UUID) -> None:
        from app.modules.auth.trusted_device_repository import TrustedDeviceRepository

        TrustedDeviceRepository(self.db).revoke(user_id, self.now_provider())

    def validate_csrf_token(self, token: str, csrf_token: str) -> bool:
        return csrf_token.isascii() and hmac.compare_digest(
            self.csrf_token_for(token), csrf_token
        )

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def csrf_token_for(self, token: str) -> str:
        digest = hmac.new(
            self.secret_key,
            f"csrf:{token}".encode(),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def _is_expired(self, auth_session: AuthSession, now: datetime) -> bool:
        return now >= min(
            self._as_utc(auth_session.idle_expires_at),
            self._as_utc(auth_session.absolute_expires_at),
        )

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    def stage_revoke_organization(self, organization_id: uuid.UUID) -> None:
        """Revoke operational access only; global authority is independent."""
        from sqlalchemy import select

        rows = self.db.scalars(
            select(AuthSession)
            .where(
                AuthSession.active_organization_id == organization_id,
                AuthSession.revoked_at.is_(None),
            )
            .with_for_update()
        ).all()
        now = self.now_provider()
        for row in rows:
            self.repository.revoke(row, now)
