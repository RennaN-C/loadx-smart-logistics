import secrets
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.database.tenancy import bind_organization
from app.modules.auth.identity_service import IdentityService
from app.modules.auth.sessions import AuthSessionService
from app.modules.auth.throttling import LoginThrottleService
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
)
from app.modules.platform.auth import fingerprint
from app.modules.platform.models import RegistrationRequest, SupportAuthorization
from app.modules.platform.repository import (
    ORGANIZATION_FIELDS,
    PlatformRepository,
    projection,
)
from app.modules.platform.schemas import (
    InvitationAccept,
    InvitationWrite,
    MembershipWrite,
    OrganizationState,
    OrganizationWrite,
    PlatformSettingsWrite,
    RegistrationWrite,
    SupportWrite,
)
from app.modules.users.service import UserService


class PlatformService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = PlatformRepository(db)

    def organization(self, identity: uuid.UUID) -> Organization:
        row = self.repo.organization(identity)
        if row is None:
            raise ApiError(404, "ORGANIZATION_NOT_FOUND", "Empresa não encontrada.")
        return row

    def create_organization(self, data: OrganizationWrite, actor_id: uuid.UUID) -> dict:
        row = self.repo.add(Organization(**data.model_dump(), status="PENDING"))
        self.repo.audit(
            actor_id,
            "ORGANIZATION_CREATED",
            row.id,
            "Cadastro pendente de aprovação",
            row.id,
        )
        self.db.commit()
        return projection(row, ORGANIZATION_FIELDS)

    def edit_organization(
        self, identity: uuid.UUID, data: OrganizationWrite, actor_id: uuid.UUID
    ) -> dict:
        row = self.organization(identity)
        for key, value in data.model_dump().items():
            setattr(row, key, value)
        if row.is_legacy:
            from app.modules.company_profile.service import CompanyProfileService

            CompanyProfileService(self.db).stage_platform_legacy_mirror(data)
        self.repo.audit(
            actor_id,
            "ORGANIZATION_UPDATED",
            row.id,
            "Identificação institucional atualizada",
            row.id,
        )
        self.db.commit()
        return projection(row, ORGANIZATION_FIELDS)

    def set_state(
        self, identity: uuid.UUID, data: OrganizationState, actor_id: uuid.UUID
    ) -> dict:
        row = self.organization(identity)
        if data.status == "ACTIVE":
            if row.status == "CANCELED":
                raise ApiError(
                    409,
                    "ORGANIZATION_CANCELED",
                    "Empresa cancelada não pode ser reativada.",
                )
            if not settings.platform_test_mode:
                raise ApiError(
                    409,
                    "TEST_MODE_REQUIRED",
                    "Ativação manual restrita ao ambiente de testes explicitamente configurado.",
                )
            if not self.repo.active_admins(identity):
                raise ApiError(
                    409,
                    "ACTIVE_ADMIN_REQUIRED",
                    "O primeiro administrador deve aceitar o convite antes da ativação.",
                )
            # Legacy commercial facts are never fabricated or overwritten.
            row.test_only = True
            row.test_access_expires_at = self.repo.now() + timedelta(
                days=data.test_days
            )
        row.status = data.status
        AuthSessionService(self.db).stage_revoke_organization(identity)
        self.repo.audit(
            actor_id, "ORGANIZATION_" + data.status, identity, data.reason, identity
        )
        self.db.commit()
        return projection(row, ORGANIZATION_FIELDS)

    def invite(
        self,
        identity: uuid.UUID,
        data: InvitationWrite,
        actor_id: uuid.UUID,
        *,
        commit: bool = True,
    ) -> dict:
        org = self.organization(identity)
        if org.status == "CANCELED":
            raise ApiError(
                409, "ORGANIZATION_UNAVAILABLE", "Empresa indisponível para convites."
            )
        now = self.repo.now()
        for old in self.repo.pending_invitations(identity, data.email):
            old.revoked_at, old.revoked_by_user_id = now, actor_id
        self.db.flush()
        token = secrets.token_urlsafe(32)
        invite = self.repo.add(
            OrganizationInvitation(
                organization_id=identity,
                email_normalized=data.email,
                role=data.role,
                token_hash=fingerprint(token),
                invited_by_user_id=actor_id,
                created_at=now,
                expires_at=now + timedelta(hours=24),
            )
        )
        self.repo.audit(
            actor_id, "INVITATION_CREATED", invite.id, data.reason, identity
        )
        if commit:
            self.db.commit()
        return {"id": invite.id, "token": token, "expires_at": invite.expires_at}

    def revoke_invitation(
        self, identity: uuid.UUID, actor_id: uuid.UUID, reason: str
    ) -> dict:
        row = self.repo.invitation(identity)
        if row is None:
            raise ApiError(404, "INVITATION_NOT_FOUND", "Convite não encontrado.")
        if row.accepted_at is not None:
            raise ApiError(409, "INVITATION_ALREADY_ACCEPTED", "Convite já aceito.")
        if row.revoked_at is None:
            row.revoked_at, row.revoked_by_user_id = self.repo.now(), actor_id
            self.repo.audit(
                actor_id, "INVITATION_REVOKED", row.id, reason, row.organization_id
            )
            self.db.commit()
        return {"revoked": True}

    def accept_invitation(self, data: InvitationAccept, client_ip: str) -> dict:
        throttle = LoginThrottleService(self.db)
        throttle.ensure_login_allowed("invitation:" + client_ip, client_ip)
        row = self.repo.invitation_by_hash(fingerprint(data.token.get_secret_value()))
        if (
            row is None
            or row.revoked_at
            or row.accepted_at
            or row.expires_at <= self.repo.now()
        ):
            self.db.rollback()
            throttle.record_failed_login("invitation:" + client_ip, client_ip)
            raise ApiError(
                400, "INVITATION_INVALID", "Convite inválido, expirado ou já utilizado."
            )
        org = self.organization(row.organization_id)
        if org.status not in {"PENDING", "ACTIVE", "SUSPENDED"}:
            raise ApiError(409, "ORGANIZATION_UNAVAILABLE", "Empresa indisponível.")
        user = UserService(self.db).get_user_by_email(row.email_normalized)
        identity = IdentityService(self.db)
        if user is None:
            user = UserService(self.db).stage_invited_identity(
                data.name, row.email_normalized, data.password.get_secret_value()
            )
        else:
            user, _ = identity.verify_account_credentials(
                row.email_normalized,
                data.password.get_secret_value(),
                data.second_factor.get_secret_value() if data.second_factor else "",
                client_ip,
                require_mfa=False,
            )
        if self.repo.membership_for_user(row.organization_id, user.id) is not None:
            raise ApiError(
                409,
                "MEMBERSHIP_EXISTS",
                "Vínculo já existente; alterações exigem gestão explícita.",
            )
        self.repo.add(
            OrganizationMembership(
                organization_id=row.organization_id,
                user_id=user.id,
                role=row.role,
                custom_profile_id=row.custom_profile_id,
                status="ACTIVE",
            )
        )
        row.accepted_at, row.accepted_by_user_id = self.repo.now(), user.id
        AuthSessionService(self.db).stage_revoke_all_for_user(user.id)
        self.repo.audit(
            user.id,
            "INVITATION_ACCEPTED",
            row.id,
            "Token de uso único e identidade verificados",
            row.organization_id,
        )
        self.db.commit()
        identity.emit_committed_security_events()
        return {
            "organization_id": row.organization_id,
            "membership_available": org.status == "ACTIVE",
            "message": "Vínculo aceito. Faça login; administradores devem concluir MFA. A operação depende da ativação da empresa.",
        }

    def update_membership(
        self,
        organization_id: uuid.UUID,
        identity: uuid.UUID,
        data: MembershipWrite,
        actor_id: uuid.UUID,
    ) -> dict:
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).serialize_mutations()
        self.organization(organization_id)
        row = self.repo.membership(organization_id, identity)
        if row is None:
            raise ApiError(404, "MEMBERSHIP_NOT_FOUND", "Vínculo não encontrado.")
        if (
            row.role == "ADMIN"
            and row.status == "ACTIVE"
            and (data.role != "ADMIN" or data.status != "ACTIVE")
            and len(self.repo.active_admins(organization_id)) <= 1
        ):
            raise ApiError(
                409, "LAST_ADMIN_REQUIRED", "Preserve o último administrador ativo."
            )
        if data.role in {"DRIVER", "CUSTOM"} and data.role != row.role:
            raise ApiError(
                409,
                "LOCAL_BINDING_REQUIRED",
                "Motoristas e perfis personalizados devem ser vinculados pela própria empresa.",
            )
        row.role, row.status = data.role, data.status
        if data.role not in {"DRIVER", "CUSTOM"}:
            row.custom_profile_id, row.driver_id = None, None
        AuthSessionService(self.db).stage_revoke_all_for_user(row.user_id)
        self.repo.audit(
            actor_id, "MEMBERSHIP_UPDATED", row.id, data.reason, organization_id
        )
        self.db.commit()
        return {"id": row.id, "status": row.status, "role": row.role}

    def submit_registration(self, data: RegistrationWrite, client_ip: str) -> dict:
        throttle = LoginThrottleService(self.db)
        throttle.ensure_login_allowed("registration:" + client_ip, client_ip)
        if self.repo.settings().get("registration_open") != "true":
            raise ApiError(
                409, "REGISTRATION_CLOSED", "Solicitações temporariamente fechadas."
            )
        throttle.record_failed_login("registration:" + client_ip, client_ip)
        self.repo.add(
            RegistrationRequest(
                **data.model_dump(exclude={"email"}), email=data.email.lower()
            )
        )
        self.db.commit()
        return {
            "message": "Solicitação recebida. Aguarde contato para verificar sua titularidade."
        }

    def issue_verification(
        self, identity: uuid.UUID, actor_id: uuid.UUID, reason: str
    ) -> dict:
        row = self.repo.registration(identity)
        if row is None or row.status != "UNVERIFIED":
            raise ApiError(
                409,
                "REQUEST_NOT_UNVERIFIED",
                "Solicitação indisponível para verificação.",
            )
        token = secrets.token_urlsafe(32)
        row.verification_hash = fingerprint(token)
        row.verification_expires_at = self.repo.now() + timedelta(hours=24)
        self.repo.audit(actor_id, "CONTACT_VERIFICATION_ISSUED", row.id, reason)
        self.db.commit()
        return {
            "token": token,
            "email": row.email,
            "expires_at": row.verification_expires_at,
        }

    def verify_contact(self, token: str, client_ip: str) -> dict:
        throttle = LoginThrottleService(self.db)
        throttle.ensure_login_allowed("verify-contact:" + client_ip, client_ip)
        row = self.repo.registration_by_hash(fingerprint(token))
        if (
            row is None
            or row.status != "UNVERIFIED"
            or not row.verification_expires_at
            or row.verification_expires_at <= self.repo.now()
        ):
            self.db.rollback()
            throttle.record_failed_login("verify-contact:" + client_ip, client_ip)
            raise ApiError(
                400, "VERIFICATION_INVALID", "Verificação inválida ou expirada."
            )
        row.status, row.verified_at, row.verification_hash = (
            "PENDING",
            self.repo.now(),
            None,
        )
        self.repo.audit(
            None,
            "CONTACT_VERIFIED",
            row.id,
            "Contato verificado por token de uso único",
        )
        self.db.commit()
        return {"verified": True}

    def decide_registration(
        self, identity: uuid.UUID, approve: bool, actor_id: uuid.UUID, reason: str
    ) -> dict:
        row = self.repo.registration(identity)
        if row is None or row.status not in {"UNVERIFIED", "PENDING"}:
            raise ApiError(409, "REQUEST_UNAVAILABLE", "Solicitação indisponível.")
        if approve and row.verified_at is None:
            raise ApiError(
                409, "CONTACT_UNVERIFIED", "Verifique o contato antes da aprovação."
            )
        result = {"status": "REJECTED"}
        if approve:
            org = self.repo.add(
                Organization(
                    legal_name=row.legal_name,
                    display_name=row.display_name,
                    email=row.email,
                    status="PENDING",
                )
            )
            row.approved_organization_id = org.id
            result = {
                "status": "APPROVED",
                "organization_id": org.id,
                "invitation": self.invite(
                    org.id,
                    InvitationWrite(email=row.email, reason=reason),
                    actor_id,
                    commit=False,
                ),
            }
        row.status = result["status"]
        self.repo.audit(
            actor_id,
            "REGISTRATION_" + row.status,
            row.id,
            reason,
            row.approved_organization_id,
        )
        self.db.commit()
        return result

    def update_settings(self, data: PlatformSettingsWrite, actor_id: uuid.UUID) -> dict:
        self.repo.put_setting(
            "registration_open", "true" if data.registration_open else "false"
        )
        self.repo.put_setting("support_contact", data.support_contact.lower())
        self.repo.audit(actor_id, "PLATFORM_SETTINGS_UPDATED", None, data.reason)
        self.db.commit()
        return self.repo.settings()

    def technical_queue(self, offset: int, actor_id: uuid.UUID) -> list[dict]:
        rows = self.repo.queue(offset)
        self.repo.audit(
            actor_id,
            "PLATFORM_QUEUE_VIEWED",
            None,
            "Consulta limitada aos metadados técnicos da fila",
        )
        self.db.commit()
        return rows

    def record_health_diagnostic(
        self, correlation_id: uuid.UUID, actor_id: uuid.UUID
    ) -> None:
        self.repo.audit(
            actor_id,
            "PLATFORM_HEALTH_VIEWED",
            correlation_id,
            "Diagnóstico global sem payloads operacionais",
        )
        self.db.commit()

    def request_support(self, data: SupportWrite, actor_id: uuid.UUID) -> dict:
        self.organization(data.organization_id)
        if not self.repo.event_belongs(data.event_id, data.organization_id):
            raise ApiError(404, "OUTBOX_NOT_FOUND", "Evento não encontrado na empresa.")
        now = self.repo.now()
        row = self.repo.add(
            SupportAuthorization(
                target_organization_id=data.organization_id,
                event_id=data.event_id,
                requested_by_user_id=actor_id,
                reason=data.reason,
                created_at=now,
                expires_at=now + timedelta(minutes=data.minutes),
            )
        )
        self.repo.audit(
            actor_id, "SUPPORT_REQUESTED", row.id, data.reason, data.organization_id
        )
        self.db.commit()
        return {"id": row.id, "status": row.status, "expires_at": row.expires_at}

    def decide_support(
        self,
        identity: uuid.UUID,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        approve: bool,
    ) -> dict:
        row = self.repo.support(identity)
        if row is None or row.target_organization_id != organization_id:
            raise ApiError(404, "SUPPORT_NOT_FOUND", "Solicitação não encontrada.")
        if row.expires_at <= self.repo.now() or row.status not in {
            "REQUESTED",
            "APPROVED",
        }:
            raise ApiError(
                409, "SUPPORT_UNAVAILABLE", "Solicitação expirada ou encerrada."
            )
        if row.requested_by_user_id == actor_id:
            raise ApiError(
                403,
                "INDEPENDENT_APPROVAL_REQUIRED",
                "Aprovação exige outro administrador autorizado da empresa.",
            )
        row.status = "APPROVED" if approve else "REVOKED"
        row.approved_by_user_id = actor_id if approve else row.approved_by_user_id
        self.repo.audit(
            actor_id, "SUPPORT_" + row.status, row.id, row.reason, organization_id
        )
        self.db.commit()
        return {"status": row.status}

    def execute_support(self, identity: uuid.UUID, actor_id: uuid.UUID) -> dict:
        from app.modules.notifications.outbox_service import OutboxService

        row = self.repo.support(identity)
        if (
            row is None
            or row.requested_by_user_id != actor_id
            or row.status != "APPROVED"
            or row.expires_at <= self.repo.now()
        ):
            raise ApiError(
                403,
                "SUPPORT_AUTHORIZATION_REQUIRED",
                "Intervenção exige autorização independente, vigente e de uso único.",
            )
        org = self.organization(row.target_organization_id)
        if org.status != "ACTIVE":
            raise ApiError(409, "ORGANIZATION_UNAVAILABLE", "Empresa indisponível.")
        context = AuthSessionService(self.db).organization_contexts.resolve(
            row.approved_by_user_id, org.id
        )
        if context is None or context.role != "ADMIN":
            raise ApiError(
                403,
                "SUPPORT_AUTHORIZATION_REVOKED",
                "O aprovador não possui mais autoridade na empresa.",
            )
        bind_organization(self.db, org.id)
        actor = UserService(self.db).get_organization_actor_for_authorization(
            row.approved_by_user_id, org.id
        )
        row.status, row.consumed_at = "CONSUMED", self.repo.now()
        self.repo.audit(actor_id, "SUPPORT_OUTBOX_RETRIED", row.id, row.reason, org.id)
        # Existing service atomically commits the scoped operational event, the
        # approving ADMIN, the consumed authorization and the actual owner audit.
        OutboxService(self.db, organization_id=org.id).retry(
            row.event_id, row.id, actor
        )
        return {"status": "CONSUMED", "action": "OUTBOX_RETRY"}
