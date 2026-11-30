"""Initial platform-owner provisioning under the off-HTTP ADR-050 contract."""

import logging
import re
import uuid

from sqlalchemy.orm import Session

from app.core.security_events import SecurityEvent, emit_security_event
from app.modules.auth.identity_service import IdentityService
from app.modules.organizations.models import PlatformOwnerGrant
from app.modules.organizations.platform_owner_repository import PlatformOwnerRepository
from app.modules.users.service import UserNotFoundError

AUDIT_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")


class PlatformOwnerBootstrapError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PlatformOwnerBootstrapService:
    """Called only by the restricted administrative command, never by HTTP.

    The operator and approval references identify the protected operational
    change record. Authorization/titularity must be verified outside the app.
    No operational membership, User.role, or commercial entitlement is modified.
    """

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = PlatformOwnerRepository(db)
        self.identity = IdentityService(db)

    def bootstrap(
        self,
        user_id: uuid.UUID,
        reason: str,
        *,
        operator_reference: str,
        approval_reference: str,
    ) -> PlatformOwnerGrant:
        if (
            not isinstance(user_id, uuid.UUID)
            or not isinstance(reason, str)
            or not reason.strip()
            or len(reason.strip()) > 255
            or not isinstance(operator_reference, str)
            or not isinstance(approval_reference, str)
            or not AUDIT_REFERENCE.fullmatch(operator_reference)
            or not AUDIT_REFERENCE.fullmatch(approval_reference)
        ):
            emit_security_event(
                SecurityEvent.PLATFORM_OWNER_BOOTSTRAP_REJECTED,
                level=logging.WARNING,
                alert=True,
                reason_code="INVALID_INPUT",
            )
            raise PlatformOwnerBootstrapError("INVALID_INPUT")
        metadata = {
            "operation_id": str(uuid.uuid4()),
            "user_id": str(user_id),
            "operator_reference": operator_reference,
            "approval_reference": approval_reference,
        }
        emit_security_event(
            SecurityEvent.PLATFORM_OWNER_BOOTSTRAP_ATTEMPTED, **metadata
        )
        try:
            if not self.repository.try_lock_bootstrap():
                raise PlatformOwnerBootstrapError("BOOTSTRAP_IN_PROGRESS")
            grants = self.repository.list_grants_for_update()
            if grants:
                if len(grants) != 1 or grants[0].id != 1:
                    raise PlatformOwnerBootstrapError("AMBIGUOUS_GRANT_STATE")
                raise PlatformOwnerBootstrapError("GRANT_ALREADY_EXISTS")
            try:
                account = self.identity.lock_account_security_state(user_id)
            except UserNotFoundError:
                raise PlatformOwnerBootstrapError("USER_NOT_ELIGIBLE") from None
            if not account.active or not account.mfa_enabled:
                raise PlatformOwnerBootstrapError("USER_NOT_ELIGIBLE")
            grant = self.repository.add_initial_grant(user_id, reason.strip())
            self.db.commit()
        except Exception as error:
            self.db.rollback()
            code = (
                error.code
                if isinstance(error, PlatformOwnerBootstrapError)
                else "PERSISTENCE_FAILED"
            )
            emit_security_event(
                SecurityEvent.PLATFORM_OWNER_BOOTSTRAP_REJECTED,
                level=logging.WARNING,
                alert=True,
                reason_code=code,
                **metadata,
            )
            raise
        emit_security_event(
            SecurityEvent.PLATFORM_OWNER_BOOTSTRAP_COMPLETED, **metadata
        )
        return grant
