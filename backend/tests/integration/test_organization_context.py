"""Real PostgreSQL checks for the internal session organization-context boundary."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.modules.access_profiles.models import AccessProfile
from app.modules.auth.models import AuthSession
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
        foreign = Organization(
            legal_name="Empresa sem vínculo", display_name="Empresa sem vínculo"
        )
        db.add(foreign)
        db.flush()
        target = {
            "missing": None,
            "foreign": foreign.id,
            "unknown": uuid.uuid4(),
        }[invalid_context]
        assert OrganizationContextService(db).resolve(user.id, target) is None
        assert (
            OrganizationMembershipRepository(db).get_active_membership(
                user.id, other.organization_id
            )
            is not None
        )


@pytest.mark.parametrize("status", ["SUSPENDED", "REMOVED"])
def test_suspended_context_is_revoked_and_fresh_login_can_select_another_active_membership(
    session_factory, status
):
    with session_factory() as db:
        user, membership = _actor(db)
        other = _other_membership(db, user.id)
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
        fresh = sessions.create_session(user.id)
        assert fresh.auth_session.active_organization_id == other.organization_id
        assert (
            sessions.resolve_session(fresh.token).organization_context.role == "ADMIN"
        )
        assert user.role == "CHECKER"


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
def test_global_compatibility_fields_do_not_grant_permissions_and_membership_changes_revoke(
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
        if stale_source == "membership":
            # A stale global ADMIN flag cannot elevate a CHECKER membership.
            assert response.status_code == 403
            assert (
                sessions.resolve_session(issued.token).organization_context.role
                == "CHECKER"
            )
        else:
            # An actual membership permission change invalidates its old snapshot.
            assert response.status_code == 401
            db.refresh(issued.auth_session)
            assert issued.auth_session.revoked_at is not None
            assert (
                sessions.resolve_session(
                    sessions.create_session(user_id).token
                ).organization_context.role
                == "ADMIN"
            )


def test_custom_profile_comes_from_membership_and_changes_revoke(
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

        sessions = AuthSessionService(db)
        issued = sessions.create_session(user.id)
        assert (
            sessions.resolve_session(
                issued.token
            ).organization_context.custom_profile_id
            == second.id
        )
        membership.custom_profile_id = first.id
        db.commit()
        with pytest.raises(AuthSessionInvalidError):
            sessions.resolve_session(issued.token)


def test_driver_comes_from_membership_and_changes_revoke(session_factory):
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

        sessions = AuthSessionService(db)
        issued = sessions.create_session(user.id)
        assert (
            sessions.resolve_session(issued.token).organization_context.driver_id
            == driver.id
        )
        assert user.driver_id is None
        membership.driver_id = None
        db.commit()
        with pytest.raises(AuthSessionInvalidError):
            sessions.resolve_session(issued.token)


def test_context_replacement_rotates_token_and_csrf_without_extending_absolute_expiry(
    session_factory,
):
    with session_factory() as db:
        user, _ = _actor(db)
        now = datetime(2026, 10, 19, tzinfo=UTC)
        sessions = AuthSessionService(db, now_provider=lambda: now)
        prior = sessions.create_session(user.id)
        unrelated = sessions.create_session(user.id)
        deadline = now + timedelta(minutes=12)
        prior.auth_session.absolute_expires_at = deadline
        db.commit()
        now += timedelta(minutes=9)

        replacement = sessions.replace_organization_context(
            prior.token, prior.csrf_token, LEGACY_ORGANIZATION_ID
        )

        assert replacement.auth_session.id != prior.auth_session.id
        assert replacement.token != prior.token
        assert replacement.csrf_token != prior.csrf_token
        assert not sessions.validate_csrf_token(replacement.token, prior.csrf_token)
        assert prior.auth_session.revoked_at == now
        assert replacement.auth_session.absolute_expires_at == deadline
        assert replacement.auth_session.idle_expires_at == deadline
        with pytest.raises(AuthSessionInvalidError):
            sessions.resolve_session(prior.token)
        assert sessions.resolve_session(replacement.token).user.id == user.id
        assert sessions.resolve_session(unrelated.token).user.id == user.id


@pytest.mark.parametrize(
    ("denied", "bad_csrf"),
    [
        ("csrf", "invalid"),
        ("csrf", "inválido"),
        ("other_organization", None),
        ("unknown", None),
    ],
)
def test_refused_context_keeps_the_original_authorized_session(
    session_factory, denied, bad_csrf
):
    with session_factory() as db:
        user, _ = _actor(db)
        other = _other_membership(db, user.id)
        other.status = "SUSPENDED"
        db.flush()
        sessions = AuthSessionService(db)
        prior = sessions.create_session(user.id)
        organization = {
            "csrf": LEGACY_ORGANIZATION_ID,
            "other_organization": other.organization_id,
            "unknown": uuid.uuid4(),
        }[denied]
        csrf = bad_csrf if bad_csrf is not None else prior.csrf_token

        with pytest.raises(AuthSessionInvalidError):
            sessions.replace_organization_context(prior.token, csrf, organization)

        assert prior.auth_session.revoked_at is None
        assert sessions.resolve_session(prior.token).user.id == user.id


def test_replacement_rechecks_membership_before_issuing_session(session_factory):
    with session_factory() as db:
        user, membership = _actor(db)
        sessions = AuthSessionService(db)
        prior = sessions.create_session(user.id)
        membership.status = "SUSPENDED"
        db.commit()

        with pytest.raises(AuthSessionInvalidError):
            sessions.replace_organization_context(
                prior.token, prior.csrf_token, LEGACY_ORGANIZATION_ID
            )

        assert prior.auth_session.revoked_at is not None
        assert (
            len(
                db.scalars(
                    select(AuthSession).where(AuthSession.user_id == user.id)
                ).all()
            )
            == 1
        )


def test_context_replacement_rolls_back_revocation_if_issuing_fails(
    session_factory, monkeypatch
):
    with session_factory() as db:
        user, _ = _actor(db)
        sessions = AuthSessionService(db)
        prior = sessions.create_session(user.id)

        def fail_issuance(_session):
            db.flush()
            raise RuntimeError("issue failed")

        monkeypatch.setattr(sessions.repository, "add", fail_issuance)

        with pytest.raises(RuntimeError, match="issue failed"):
            sessions.replace_organization_context(
                prior.token, prior.csrf_token, LEGACY_ORGANIZATION_ID
            )

        assert sessions.resolve_session(prior.token).user.id == user.id


def test_concurrent_replacements_of_same_session_commit_once(committed_session_factory):
    factory = committed_session_factory
    with factory() as db:
        user, _ = _actor(db)
        user_id = user.id
        prior = AuthSessionService(db).create_session(user_id)

    barrier = Barrier(2)

    def replace():
        with factory() as db:
            sessions = AuthSessionService(db)
            barrier.wait(timeout=10)
            try:
                return sessions.replace_organization_context(
                    prior.token, prior.csrf_token, LEGACY_ORGANIZATION_ID
                ).token
            except AuthSessionInvalidError:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens = list(pool.map(lambda _: replace(), range(2)))

    assert tokens.count(None) == 1
    with factory() as db:
        rows = db.scalars(
            select(AuthSession).where(AuthSession.user_id == user_id)
        ).all()
        assert len(rows) == 2
        assert sum(row.revoked_at is None for row in rows) == 1
        issued = next(token for token in tokens if token is not None)
        assert AuthSessionService(db).resolve_session(issued).user.id == user_id


def test_organization_options_expose_only_eligible_membership(client, session_factory):
    with session_factory() as db:
        user, _ = _actor(db)
        other = _other_membership(db, user.id)
        prior = AuthSessionService(db).create_session(user.id)
        legal = db.get(Organization, LEGACY_ORGANIZATION_ID)
        headers = {
            "Cookie": f"{settings.session_cookie_name}={prior.token}",
            "X-Company-ID": str(other.organization_id),
        }

        response = client.get("/api/v1/auth/organizations", headers=headers)

        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-CSRF-Token"] == prior.csrf_token
        assert response.json() == {
            "active_organization_id": str(LEGACY_ORGANIZATION_ID),
            "organizations": [
                {
                    "id": str(other.organization_id),
                    "display_name": "Empresa B",
                    "role": "ADMIN",
                },
                {
                    "id": str(LEGACY_ORGANIZATION_ID),
                    "display_name": legal.display_name,
                    "role": "CHECKER",
                },
            ],
        }


def test_http_switch_rotates_cookie_and_keeps_existing_contract(
    client, session_factory
):
    with session_factory() as db:
        user, _ = _actor(db)
        prior = AuthSessionService(db).create_session(user.id)
        headers = {"Cookie": f"{settings.session_cookie_name}={prior.token}"}
        body = {"organization_id": str(LEGACY_ORGANIZATION_ID)}
        url = "/api/v1/auth/organizations/switch"

        no_csrf = client.post(url, json=body, headers=headers)
        assert no_csrf.status_code == 403
        assert no_csrf.json()["code"] == "AUTH_CSRF_INVALID"
        headers["X-CSRF-Token"] = prior.csrf_token
        response = client.post(url, json=body, headers=headers)

        assert response.status_code == 200, response.text
        new_token = response.cookies[settings.session_cookie_name]
        assert response.json()["active_organization_id"] == body["organization_id"]
        assert "httponly" in response.headers["Set-Cookie"].lower()
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-CSRF-Token"] != prior.csrf_token
        assert new_token != prior.token
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        assert client.get("/api/v1/auth/me").status_code == 200


@pytest.mark.parametrize("has_membership", [True, False])
def test_http_switch_refuses_unavailable_target_without_new_cookie(
    client, session_factory, has_membership
):
    with session_factory() as db:
        user, _ = _actor(db)
        target = (
            _other_membership(db, user.id).organization_id
            if has_membership
            else uuid.uuid4()
        )
        if has_membership:
            db.get(Organization, target).status = "SUSPENDED"
            db.flush()
        prior = AuthSessionService(db).create_session(user.id)
        headers = {
            "Cookie": f"{settings.session_cookie_name}={prior.token}",
            "X-CSRF-Token": prior.csrf_token,
        }
        response = client.post(
            "/api/v1/auth/organizations/switch",
            json={"organization_id": str(target)},
            headers=headers,
        )

        assert response.status_code == 403
        assert response.json()["code"] == "AUTH_ORGANIZATION_UNAVAILABLE"
        assert "Set-Cookie" not in response.headers
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
