"""Public organization-context boundary for authenticated identity services."""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.organizations.models import LEGACY_ORGANIZATION_ID
from app.modules.organizations.repository import OrganizationMembershipRepository
from app.modules.users.models import User


@dataclass(frozen=True)
class AvailableOrganization:
    id: uuid.UUID
    display_name: str
    role: str


@dataclass(frozen=True)
class ResolvedOrganizationContext:
    organization_id: uuid.UUID
    membership_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    custom_profile_id: uuid.UUID | None
    driver_id: uuid.UUID | None

    def matches_legacy_authorization(self, user: User) -> bool:
        """Verify the legacy fields still used by operational services."""
        return (
            self.organization_id == LEGACY_ORGANIZATION_ID
            and self.user_id == user.id
            and self.role == user.role
            and self.custom_profile_id == user.custom_profile_id
            and self.driver_id == user.driver_id
        )


class OrganizationContextService:
    """Resolve membership facts without granting operational permissions.

    Callers authenticate the global identity first. Organization selection and
    multi-organization operation remain disabled until the remaining gates pass.
    """

    def __init__(self, db: Session) -> None:
        self.repository = OrganizationMembershipRepository(db)

    def list_available(self, user_id: uuid.UUID) -> list[AvailableOrganization]:
        return [
            AvailableOrganization(*row)
            for row in self.repository.list_available_organizations(user_id)
        ]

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
