"""Public organization-context boundary for authenticated identity services."""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.organizations.repository import OrganizationMembershipRepository


@dataclass(frozen=True)
class ResolvedOrganizationContext:
    organization_id: uuid.UUID
    membership_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    custom_profile_id: uuid.UUID | None
    driver_id: uuid.UUID | None


class OrganizationContextService:
    """Resolve membership facts without granting operational permissions.

    Callers authenticate the global identity first. Organization selection and
    multi-organization operation remain disabled until the remaining gates pass.
    """

    def __init__(self, db: Session) -> None:
        self.repository = OrganizationMembershipRepository(db)

    def resolve(
        self, user_id: uuid.UUID, organization_id: uuid.UUID | None
    ) -> ResolvedOrganizationContext | None:
        if organization_id != LEGACY_ORGANIZATION_ID:
            return None
        membership = self.repository.get_active_membership(user_id, organization_id)
        if membership is None:
            return None
        return ResolvedOrganizationContext(
            organization_id=membership.organization_id,
            membership_id=membership.id,
            user_id=membership.user_id,
            role=membership.role,
            custom_profile_id=membership.custom_profile_id,
            driver_id=membership.driver_id,
        )
