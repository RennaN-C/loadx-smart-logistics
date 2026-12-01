import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.tenancy import organization_id_for
from app.modules.company_profile.models import CompanyProfile
from app.modules.company_profile.repository import CompanyProfileRepository
from app.modules.company_profile.schemas import CompanyProfileInput
from app.modules.organizations.models import LEGACY_ORGANIZATION_ID, Organization
from app.modules.status_history.schemas import AuditEventCreate
from app.modules.status_history.service import AuditService


class CompanyProfileService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = CompanyProfileRepository(db)
        self.audit = AuditService(db)

    def get(self) -> CompanyProfile | None:
        if organization_id_for(self.db) != LEGACY_ORGANIZATION_ID:
            return self.db.get(Organization, organization_id_for(self.db))
        return self.repository.get()

    def update(self, data: CompanyProfileInput, actor_id: uuid.UUID) -> CompanyProfile:
        if organization_id_for(self.db) != LEGACY_ORGANIZATION_ID:
            return self._update_organization(data, actor_id)
        values = data.model_dump()
        try:
            profile, created = self.repository.lock_or_create(values)
            changed = (
                list(values)
                if created
                else [
                    key
                    for key, value in values.items()
                    if getattr(profile, key) != value
                ]
            )
            for key, value in values.items():
                setattr(profile, key, value)
            # G01 transitional mirror: the legacy endpoint stays compatible
            # until all consumers read the organization scoped institution.
            organization = self.db.get(Organization, LEGACY_ORGANIZATION_ID)
            if organization is None or not organization.is_legacy:
                raise RuntimeError("Legacy organization is missing or invalid.")
            for key, value in values.items():
                setattr(organization, key, value)
            if changed:
                profile.updated_at = datetime.now(timezone.utc)
                self.audit.stage_administrative_event(
                    AuditEventCreate(
                        event_type="COMPANY_PROFILE_CREATED"
                        if created
                        else "COMPANY_PROFILE_UPDATED",
                        entity_type="COMPANY_PROFILE",
                        entity_id=profile.id,
                        actor_id=actor_id,
                        changed_fields=changed,
                    )
                )
            self.db.commit()
            self.db.refresh(profile)
            return profile
        except Exception:
            self.db.rollback()
            raise

    def _update_organization(self, data, actor_id):
        organization = self.db.scalar(
            select(Organization)
            .where(Organization.id == organization_id_for(self.db))
            .with_for_update()
        )
        values = data.model_dump()
        changed = [
            key for key, value in values.items() if getattr(organization, key) != value
        ]
        try:
            for key, value in values.items():
                setattr(organization, key, value)
            if changed:
                self.audit.stage_administrative_event(
                    AuditEventCreate(
                        event_type="COMPANY_PROFILE_UPDATED",
                        entity_type="COMPANY_PROFILE",
                        entity_id=organization.id,
                        actor_id=actor_id,
                        changed_fields=changed,
                    )
                )
            self.db.commit()
            self.db.refresh(organization)
            return organization
        except Exception:
            self.db.rollback()
            raise

    def stage_platform_legacy_mirror(self, data: CompanyProfileInput) -> None:
        """Institutional write only; global caller owns its separate audit/commit."""
        profile, _ = self.repository.lock_or_create(data.model_dump())
        for key, value in data.model_dump().items():
            setattr(profile, key, value)
