"""Global identity protection includes privileged memberships in any active company."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.schemas import MFA_REQUIRED_ROLES
from app.modules.organizations.models import (
    Organization,
    OrganizationMembership,
    PlatformOwnerGrant,
)
from app.modules.users.models import User


def requires_mfa(db: Session, user: User) -> bool:
    if (
        db.scalar(
            select(PlatformOwnerGrant.id).where(PlatformOwnerGrant.user_id == user.id)
        )
        is not None
    ):
        return True
    if user.role in MFA_REQUIRED_ROLES:
        return True
    return (
        db.scalar(
            select(OrganizationMembership.id)
            .join(
                Organization, Organization.id == OrganizationMembership.organization_id
            )
            .where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "ACTIVE",
                Organization.status == "ACTIVE",
                OrganizationMembership.role.in_(MFA_REQUIRED_ROLES),
            )
            .limit(1)
        )
        is not None
    )
