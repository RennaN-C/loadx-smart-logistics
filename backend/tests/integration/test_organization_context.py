"""Real PostgreSQL checks for the internal session organization-context boundary."""

import uuid
from dataclasses import FrozenInstanceError

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.modules.access_profiles.models import AccessProfile
from app.modules.auth.sessions import AuthSessionInvalidError, AuthSessionService
from app.modules.drivers.models import Driver
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    Organization,
    OrganizationMembership,
)
from app.modules.organizations.repository import OrganizationMembershipRepository
from app.modules.organizations.service import OrganizationContextService
from app.modules.users.models import User


def _actor(db):
    user = User(
        name="Identidade fictícia contextual",
        email=f"{uuid.uuid4().hex}@example.test",
        password_hash="fixture-only",
        role="CHECKER",
        active=True,
    )
    db.add(user)
    db.flush()
    membership = OrganizationMembershipRepository(db).sync_legacy_membership(user)
    return user, membership


def _other_membership(db, user_id):
    organization = Organization(
        legal_name="Outra organização fictícia",
        display_name="Empresa B",
        status="ACTIVE",
    )
    db.add(organization)
    db.flush()
    membership = OrganizationMembership(
        organization_id=organization.id, user_id=user_id, role="ADMIN", status="ACTIVE"
    )
    db.add(membership)
    db.flush()
    return membership


def test_issued_and_resolved_session_use_validated_legacy_membership(session_factory):
    with session_factory() as db:
        user, membership = _actor(db)
        other = _other_membership(db, user.id)
        sessions = AuthSessionService(db)
        issued = sessions.create_session(user.id)
        resolved = sessions.resolve_session(issued.token)
        context = resolved.organization_context

        assert issued.auth_session.active_organization_id == LEGACY_ORGANIZATION_ID
        assert context.organization_id == LEGACY_ORGANIZATION_ID
        assert context.user_id == user.id
        assert context.membership_id == membership.id
        assert context.membership_id != other.id
        assert context.role == "CHECKER"
        assert context.custom_profile_id is None
        assert context.driver_id is None
        with pytest.raises(FrozenInstanceError):
            context.role = "ADMIN"


@pytest.mark.parametrize("invalid_context", ["missing", "foreign", "unknown"])
def test_context_resolution_never_falls_back_to_a_different_organization(
    session_factory, invalid_context
):
    with session_factory() as db:
        user, _ = _actor(db)
        other = _other_membership(db, user.id)
        target = {
            "missing": None,
            "foreign": other.organization_id,
            "unknown": uuid.uuid4(),
        }[invalid_context]
        assert OrganizationContextService(db).resolve(user.id, target) is None
        assert (
            OrganizationMembershipRepository(db).get_active_membership(
                user.id, other.organization_id
            )
            is None
        )


@pytest.mark.parametrize("status", ["SUSPENDED", "REMOVED"])
def test_other_active_admin_membership_cannot_replace_suspended_legacy_context(
    session_factory, status
):
    with session_factory() as db:
        user, membership = _actor(db)
        _other_membership(db, user.id)
        sessions = AuthSessionService(db)
        issued = sessions.create_session(user.id)
        membership.status = status
        db.commit()

        assert (
            OrganizationContextService(db).resolve(user.id, LEGACY_ORGANIZATION_ID)
            is None
        )
        with pytest.raises(AuthSessionInvalidError):
            sessions.resolve_session(issued.token)
        db.refresh(issued.auth_session)
        assert issued.auth_session.revoked_at is not None
        with pytest.raises(AuthSessionInvalidError):
            sessions.create_session(user.id)


@pytest.mark.parametrize("status", ["PENDING", "SUSPENDED", "CANCELED"])
def test_context_refuses_inactive_organization_even_with_active_membership(
    session_factory, status
):
    with session_factory() as db:
        user, _ = _actor(db)
        db.get(Organization, LEGACY_ORGANIZATION_ID).status = status
        db.flush()
        assert (
            OrganizationContextService(db).resolve(user.id, LEGACY_ORGANIZATION_ID)
            is None
        )


def test_reusing_resolver_reads_fresh_membership_and_preserves_previous_snapshot(
    session_factory,
):
    with session_factory() as db:
        user, membership = _actor(db)
        resolver = OrganizationContextService(db)
        first = resolver.resolve(user.id, LEGACY_ORGANIZATION_ID)
        # Core SQL deliberately leaves the loaded membership stale in the identity map.
        db.execute(
            text(
                "UPDATE organization_memberships SET role='LOGISTICS_MANAGER' WHERE id=:id"
            ),
            {"id": membership.id},
        )
        assert membership.role == "CHECKER"
        second = resolver.resolve(user.id, LEGACY_ORGANIZATION_ID)

        assert first.role == "CHECKER"
        assert second.role == "LOGISTICS_MANAGER"
        assert user.role == "CHECKER"
        assert first.membership_id == second.membership_id


@pytest.mark.parametrize("role", ["CUSTOM", "DRIVER"])
def test_context_projects_profile_and_driver_from_membership_not_global_user(
    session_factory, role
):
    with session_factory() as db:
        user, membership = _actor(db)
        if role == "CUSTOM":
            profile = AccessProfile(
                organization_id=LEGACY_ORGANIZATION_ID,
                name="Perfil contextual",
                name_key="perfil contextual",
                description="Fictício",
            )
            db.add(profile)
            db.flush()
            membership.custom_profile_id = profile.id
        else:
            driver = Driver(
                organization_id=LEGACY_ORGANIZATION_ID,
                name="Motorista fictício",
                document="00000000000",
                phone="11900000000",
                license_number="00000000000",
            )
            db.add(driver)
            db.flush()
            membership.driver_id = driver.id
        membership.role = role
        db.flush()
        context = OrganizationContextService(db).resolve(
            user.id, LEGACY_ORGANIZATION_ID
        )

        assert context.role == role
        assert context.custom_profile_id == membership.custom_profile_id
        assert context.driver_id == membership.driver_id
        assert user.role == "CHECKER"
        assert user.custom_profile_id is None
        assert user.driver_id is None


def test_user_without_membership_has_no_context(session_factory):
    with session_factory() as db:
        assert (
            OrganizationContextService(db).resolve(uuid.uuid4(), LEGACY_ORGANIZATION_ID)
            is None
        )


@pytest.mark.parametrize("stale_source", ["membership", "global_user"])
def test_role_disagreement_revokes_session_and_blocks_operational_authorization(
    client, session_factory, stale_source
):
    with session_factory() as db:
        user, membership = _actor(db)
        _other_membership(db, user.id)
        user_id = user.id
        sessions = AuthSessionService(db)
        issued = sessions.create_session(user_id)
        headers = {"Cookie": f"{settings.session_cookie_name}={issued.token}"}

        active_source = user if stale_source == "membership" else membership
        active_source.role = "ADMIN"
        db.commit()

        response = client.get("/api/v1/access-profiles/permissions", headers=headers)
        assert response.status_code == 401
        assert response.json()["code"] == "AUTH_INVALID_TOKEN"
        db.refresh(issued.auth_session)
        assert issued.auth_session.revoked_at is not None
        with pytest.raises(AuthSessionInvalidError):
            sessions.create_session(user_id)


def test_custom_profile_disagreement_refuses_session_even_when_roles_match(
    session_factory,
):
    with session_factory() as db:
        user, membership = _actor(db)
        first = AccessProfile(name="Perfil A", name_key="perfil a", description="")
        second = AccessProfile(name="Perfil B", name_key="perfil b", description="")
        db.add_all([first, second])
        db.flush()
        user.role = membership.role = "CUSTOM"
        user.custom_profile_id = first.id
        membership.custom_profile_id = second.id
        db.flush()

        with pytest.raises(AuthSessionInvalidError):
            AuthSessionService(db).create_session(user.id)


def test_driver_disagreement_refuses_session_even_when_roles_match(session_factory):
    with session_factory() as db:
        user, membership = _actor(db)
        driver = Driver(
            organization_id=LEGACY_ORGANIZATION_ID,
            name="Motorista fictício",
            document="00000000000",
            phone="11900000000",
            license_number="00000000000",
        )
        db.add(driver)
        db.flush()
        user.role = membership.role = "DRIVER"
        membership.driver_id = driver.id
        db.flush()

        with pytest.raises(AuthSessionInvalidError):
            AuthSessionService(db).create_session(user.id)
