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
        """Historical compatibility diagnostic; runtime authorization uses the membership."""
        return (
            self.organization_id == LEGACY_ORGANIZATION_ID
            and self.user_id == user.id
            and self.role == user.role
            and self.custom_profile_id == user.custom_profile_id
            and self.driver_id == user.driver_id
        )


class OrganizationContextService:
    """Resolve fresh active membership and organization facts for session authorization."""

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
        if organization_id is None:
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


class OrganizationActor:
    """Identity plus current membership facts; never mutate global User RBAC fields."""

    def __init__(self, user: User, context: ResolvedOrganizationContext):
        self.membership_active = True
        self.identity = user
        self.role = context.role
        self.custom_profile_id = context.custom_profile_id
        self.driver_id = context.driver_id
        self.organization_id = context.organization_id

    def __getattr__(self, name):
        return getattr(self.identity, name)

    @property
    def permissions(self):
        from app.modules.access_profiles.catalog import permissions_for

        return sorted(permissions_for(self))

    @property
    def custom_profile_name(self):
        return getattr(self, "_custom_profile_name", None)

    @property
    def active(self):
        return self.identity.active and self.membership_active


def refresh_authorization(db: Session, user):
    """Recheck an in-flight assistant action without overwriting global identity roles."""
    if not isinstance(user, OrganizationActor):
        db.refresh(user)
        return
    db.refresh(user.identity)
    context = OrganizationContextService(db).resolve(user.id, user.organization_id)
    if context is None:
        user.membership_active = False
        return
    user.role = context.role
    user.custom_profile_id = context.custom_profile_id
    user.driver_id = context.driver_id
    from app.modules.access_profiles.service import ProfileService

    ProfileService(db).resolve(user, lock=True)
