"""Allowlisted control-plane projections. No logistics payloads or documents."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.auth.models import AuthFactor
from app.modules.notifications.outbox_models import OutboxEvent
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    PlatformOwnerGrant,
)
from app.modules.platform.models import (
    PlatformAuditEvent,
    PlatformSession,
    PlatformSetting,
    RegistrationRequest,
    SupportAuthorization,
)
from app.modules.users.models import User


def projection(record: Any, fields: str) -> dict[str, Any]:
    return {key: getattr(record, key) for key in fields.split()}


ORGANIZATION_FIELDS = "id legal_name display_name cnpj phone email logo_reference status test_only test_access_expires_at created_at updated_at"
AUDIT_FIELDS = "id actor_id action target_id target_organization_id reason created_at"
SUPPORT_FIELDS = "id target_organization_id event_id requested_by_user_id approved_by_user_id reason status expires_at consumed_at"
REQUEST_FIELDS = "id legal_name display_name email status verified_at approved_organization_id created_at"


class PlatformRepository:
    def __init__(self, db: Session):
        self.db = db

    def add(self, row: Any) -> Any:
        self.db.add(row)
        self.db.flush()
        return row

    def audit(
        self,
        actor_id: uuid.UUID | None,
        action: str,
        target_id: uuid.UUID | None,
        reason: str,
        organization_id: uuid.UUID | None = None,
    ) -> None:
        self.add(
            PlatformAuditEvent(
                actor_id=actor_id,
                action=action,
                target_id=target_id,
                reason=reason,
                target_organization_id=organization_id,
            )
        )

    def owner(self, user_id: uuid.UUID) -> bool:
        return (
            self.db.scalar(
                select(PlatformOwnerGrant.id).where(
                    PlatformOwnerGrant.id == 1, PlatformOwnerGrant.user_id == user_id
                )
            )
            == 1
        )

    def account(self, email: str) -> User | None:
        return self.db.scalar(select(User).where(User.email == email.lower()))

    def account_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.db.get(User, user_id)

    def factor(self, user_id: uuid.UUID) -> AuthFactor | None:
        return self.db.scalar(
            select(AuthFactor)
            .where(AuthFactor.user_id == user_id)
            .execution_options(populate_existing=True)
        )

    def session(self, token_hash: str) -> PlatformSession | None:
        return self.db.scalar(
            select(PlatformSession)
            .where(PlatformSession.token_hash == token_hash)
            .with_for_update()
        )

    def organization(self, identity: uuid.UUID) -> Organization | None:
        return self.db.scalar(
            select(Organization)
            .where(Organization.id == identity)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def organizations(self, offset: int = 0) -> list[dict]:
        return [
            projection(row, ORGANIZATION_FIELDS)
            for row in self.db.scalars(
                select(Organization)
                .order_by(Organization.created_at.desc(), Organization.id)
                .offset(offset)
                .limit(100)
            )
        ]

    def dashboard(self) -> dict:
        return {
            "organizations": dict(
                self.db.execute(
                    select(Organization.status, func.count()).group_by(
                        Organization.status
                    )
                ).all()
            ),
            "memberships": dict(
                self.db.execute(
                    select(OrganizationMembership.status, func.count()).group_by(
                        OrganizationMembership.status
                    )
                ).all()
            ),
            "registration_requests": dict(
                self.db.execute(
                    select(RegistrationRequest.status, func.count()).group_by(
                        RegistrationRequest.status
                    )
                ).all()
            ),
            "queue": dict(
                self.db.execute(
                    select(OutboxEvent.status, func.count()).group_by(
                        OutboxEvent.status
                    )
                ).all()
            ),
        }

    def memberships(self, organization_id: uuid.UUID) -> list[dict]:
        return [
            {
                "id": m.id,
                "user_id": m.user_id,
                "name": u.name,
                "email": u.email,
                "role": m.role,
                "status": m.status,
            }
            for m, u in self.db.execute(
                select(OrganizationMembership, User)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(OrganizationMembership.organization_id == organization_id)
                .order_by(User.name)
                .limit(200)
            )
        ]

    def membership(
        self, organization_id: uuid.UUID, membership_id: uuid.UUID
    ) -> OrganizationMembership | None:
        return self.db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.id == membership_id,
            )
            .with_for_update()
        )

    def active_admins(self, organization_id: uuid.UUID) -> list[OrganizationMembership]:
        return list(
            self.db.scalars(
                select(OrganizationMembership)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.role == "ADMIN",
                    OrganizationMembership.status == "ACTIVE",
                    User.active.is_(True),
                )
                .with_for_update()
            )
        )

    def invitation(self, identity: uuid.UUID) -> OrganizationInvitation | None:
        return self.db.scalar(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.id == identity)
            .with_for_update()
        )

    def invitation_by_hash(self, value: str) -> OrganizationInvitation | None:
        return self.db.scalar(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.token_hash == value)
            .with_for_update()
        )

    def invitations(self, organization_id: uuid.UUID) -> list[dict]:
        fields = "id organization_id email_normalized role expires_at accepted_at revoked_at created_at"
        return [
            projection(i, fields)
            for i in self.db.scalars(
                select(OrganizationInvitation)
                .where(OrganizationInvitation.organization_id == organization_id)
                .order_by(OrganizationInvitation.created_at.desc())
                .limit(100)
            )
        ]

    def pending_invitations(
        self, organization_id: uuid.UUID, email: str
    ) -> list[OrganizationInvitation]:
        return list(
            self.db.scalars(
                select(OrganizationInvitation)
                .where(
                    OrganizationInvitation.organization_id == organization_id,
                    OrganizationInvitation.email_normalized == email,
                    OrganizationInvitation.accepted_at.is_(None),
                    OrganizationInvitation.revoked_at.is_(None),
                )
                .with_for_update()
            )
        )

    def membership_for_user(
        self, organization_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrganizationMembership | None:
        return self.db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
            )
            .with_for_update()
        )

    def registration(self, identity: uuid.UUID) -> RegistrationRequest | None:
        return self.db.scalar(
            select(RegistrationRequest)
            .where(RegistrationRequest.id == identity)
            .with_for_update()
        )

    def registration_by_hash(self, value: str) -> RegistrationRequest | None:
        return self.db.scalar(
            select(RegistrationRequest)
            .where(RegistrationRequest.verification_hash == value)
            .with_for_update()
        )

    def requests(self) -> list[dict]:
        return [
            projection(i, REQUEST_FIELDS)
            for i in self.db.scalars(
                select(RegistrationRequest)
                .order_by(RegistrationRequest.created_at.desc())
                .limit(100)
            )
        ]

    def audit_entries(self, offset: int = 0) -> list[dict]:
        return [
            projection(i, AUDIT_FIELDS)
            for i in self.db.scalars(
                select(PlatformAuditEvent)
                .order_by(PlatformAuditEvent.created_at.desc(), PlatformAuditEvent.id)
                .offset(offset)
                .limit(100)
            )
        ]

    def settings(self) -> dict[str, str]:
        return dict(
            self.db.execute(select(PlatformSetting.key, PlatformSetting.value)).all()
        )

    def put_setting(self, key: str, value: str) -> None:
        row = self.db.get(PlatformSetting, key)
        if row is None:
            self.add(PlatformSetting(key=key, value=value))
        else:
            row.value = value

    def queue(self, offset: int = 0) -> list[dict]:
        fields = (
            "id organization_id status attempt_count next_attempt_at last_error_code"
        )
        return [
            projection(i, fields)
            for i in self.db.scalars(
                select(OutboxEvent)
                .order_by(OutboxEvent.updated_at.desc(), OutboxEvent.id)
                .offset(offset)
                .limit(100)
            )
        ]

    def event_belongs(self, event_id: uuid.UUID, organization_id: uuid.UUID) -> bool:
        return (
            self.db.scalar(
                select(OutboxEvent.id).where(
                    OutboxEvent.id == event_id,
                    OutboxEvent.organization_id == organization_id,
                )
            )
            is not None
        )

    def support(self, identity: uuid.UUID) -> SupportAuthorization | None:
        return self.db.scalar(
            select(SupportAuthorization)
            .where(SupportAuthorization.id == identity)
            .with_for_update()
        )

    def support_requests(self, organization_id: uuid.UUID | None = None) -> list[dict]:
        query = select(SupportAuthorization)
        if organization_id is not None:
            query = query.where(
                SupportAuthorization.target_organization_id == organization_id
            )
        return [
            projection(i, SUPPORT_FIELDS)
            for i in self.db.scalars(
                query.order_by(SupportAuthorization.created_at.desc()).limit(100)
            )
        ]

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)
