import uuid
from collections.abc import Sequence

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    Organization,
    OrganizationMembership,
)
from app.modules.users.models import User


class LegacyOrganizationMissingError(RuntimeError):
    pass


class OrganizationMembershipRepository:
    """Membership persistence used by the single-organization compatibility path."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def sync_legacy_membership(self, user: User) -> OrganizationMembership:
        organization = self.db.get(Organization, LEGACY_ORGANIZATION_ID)
        if organization is None or organization.status != "ACTIVE":
            raise LegacyOrganizationMissingError(
                "A organização legada ativa não foi inicializada."
            )

        membership = self.db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == LEGACY_ORGANIZATION_ID,
                OrganizationMembership.user_id == user.id,
            )
            .with_for_update()
        )
        if membership is None:
            membership = OrganizationMembership(
                organization_id=LEGACY_ORGANIZATION_ID,
                user_id=user.id,
                role=user.role,
                custom_profile_id=user.custom_profile_id,
                driver_id=user.driver_id,
                status="ACTIVE",
            )
            self.db.add(membership)
        else:
            # Keep legacy consumers aligned with the validated context.
            # User edits preserve the current membership status.
            membership.role = user.role
            membership.custom_profile_id = user.custom_profile_id
            membership.driver_id = user.driver_id
            self.db.add(membership)

        self.db.flush()
        return membership

    def active_organization_id_for_user(self, user_id: uuid.UUID) -> uuid.UUID | None:
        memberships = self.list_available_organizations(user_id)
        return next(
            (row[0] for row in memberships if row[0] == LEGACY_ORGANIZATION_ID),
            memberships[0][0] if memberships else None,
        )

    def get_active_membership(
        self, user_id: uuid.UUID, organization_id: uuid.UUID
    ) -> OrganizationMembership | None:
        """Read fresh membership data within the enabled legacy boundary."""
        return self.db.scalar(
            self._available_memberships(user_id)
            .where(OrganizationMembership.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )

    def list_available_organizations(
        self, user_id: uuid.UUID
    ) -> Sequence[tuple[uuid.UUID, str, str]]:
        statement = (
            self._available_memberships(user_id)
            .with_only_columns(
                Organization.id, Organization.display_name, OrganizationMembership.role
            )
            .order_by(Organization.display_name, Organization.id)
        )
        return self.db.execute(statement).tuples().all()

    @staticmethod
    def _available_memberships(
        user_id: uuid.UUID,
    ) -> Select[tuple[OrganizationMembership]]:
        return (
            select(OrganizationMembership)
            .join(
                Organization, Organization.id == OrganizationMembership.organization_id
            )
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "ACTIVE",
                Organization.status == "ACTIVE",
                or_(
                    Organization.test_only.is_(False),
                    and_(
                        Organization.test_only.is_(True),
                        settings.platform_test_mode,
                        Organization.test_access_expires_at > func.now(),
                    ),
                ),
            )
        )

    def has_membership_for_user(self, user_id: uuid.UUID) -> bool:
        return (
            self.db.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == user_id)
                .limit(1)
            )
            is not None
        )

    def is_active_member(self, user_id: uuid.UUID, organization_id: uuid.UUID) -> bool:
        return self.get_active_membership(user_id, organization_id) is not None
