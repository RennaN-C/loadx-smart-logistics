"""Real HTTP/PostgreSQL control-plane authority, onboarding and scoped intervention."""

import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.core.security import hash_password
from app.database.tenancy import bind_organization
from app.modules.auth.models import AuthFactor
from app.modules.auth.sessions import AuthSessionService
from app.modules.auth.totp import encrypt_secret, totp_code
from app.modules.notifications.outbox_models import OutboxEvent
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.organizations.platform_owner_service import (
    PlatformOwnerBootstrapService,
)
from app.modules.platform.models import (
    PlatformAuditEvent,
    PlatformSession,
    RegistrationRequest,
)
from app.modules.users.models import User
from tests.integration.auth_helpers import issue_session_headers

BASE = "/api/v1/platform"
PASSWORD = "Frase de teste privada!2026"
SECRET = "JBSWY3DPEHPK3PXP"
REASON = "Homologação fictícia autorizada"


def assert_status(response, status):
    assert response.status_code == status, response.text
    return response.json() if status != 204 else None


def account(factory, role="CHECKER", *, mfa=True):
    with factory() as db:
        user = User(
            name="Conta fictícia",
            email=f"{uuid.uuid4()}@example.test",
            role=role,
            active=True,
            password_hash=hash_password(PASSWORD),
        )
        db.add(user)
        db.flush()
        if mfa:
            db.add(
                AuthFactor(
                    user_id=user.id,
                    enabled=True,
                    encrypted_secret=encrypt_secret(
                        SECRET, settings.mfa_encryption_key.get_secret_value()
                    ),
                )
            )
        db.commit()
        return user.id, user.email


@pytest.fixture
def owner(client, session_factory):
    user_id, email = account(session_factory)
    with session_factory() as db:
        PlatformOwnerBootstrapService(db).bootstrap(
            user_id,
            REASON,
            operator_reference="operator-test",
            approval_reference="CHANGE-TEST",
        )
    response = client.post(
        BASE + "/session",
        json={
            "email": email,
            "password": PASSWORD,
            "code": totp_code(SECRET, int(time.time()) // 30),
        },
    )
    assert_status(response, 200)
    headers = {
        "Cookie": f"loadx_platform_session={response.cookies['loadx_platform_session']}",
        "X-CSRF-Token": response.headers["X-CSRF-Token"],
    }
    client.cookies.clear()
    return user_id, headers


def create_org(client, owner, name="Empresa fictícia"):
    return assert_status(
        client.post(
            BASE + "/organizations",
            headers=owner[1],
            json={"legal_name": name, "display_name": name},
        ),
        201,
    )


def accept_admin(client, owner, org, email):
    issued = assert_status(
        client.post(
            BASE + f"/organizations/{org['id']}/invitations",
            headers=owner[1],
            json={"email": email, "reason": REASON},
        ),
        201,
    )
    result = assert_status(
        client.post(
            BASE + "/public/invitations/accept",
            json={
                "token": issued["token"],
                "name": "Administrador fictício",
                "password": PASSWORD,
            },
        ),
        200,
    )
    return issued, result


def operational_headers(factory, user_id, organization_id):
    with factory() as db:
        issued = AuthSessionService(db).create_session(user_id)
        if issued.auth_session.active_organization_id != uuid.UUID(
            str(organization_id)
        ):
            current = AuthSessionService(db).resolve_session(issued.token)
            issued, _ = AuthSessionService(db).switch_organization(
                current, uuid.UUID(str(organization_id))
            )
        return {
            "Cookie": f"{settings.session_cookie_name}={issued.token}",
            "X-CSRF-Token": issued.csrf_token,
        }


def test_global_authority_never_becomes_operational_or_admin_elevation(
    client, session_factory, owner
):
    owner_id, headers = owner
    assert_status(client.get(BASE + "/dashboard", headers=headers), 200)
    assert client.get("/api/v1/customers", headers=headers).status_code == 401
    assert client.get("/api/v1/auth/organizations", headers=headers).status_code == 401
    with session_factory() as db:
        assert (
            db.scalar(
                select(OrganizationMembership).where(
                    OrganizationMembership.user_id == owner_id
                )
            )
            is None
        )
        assert db.get(User, owner_id).role == "CHECKER"
    admin_id, email = account(session_factory, "ADMIN")
    tenant_headers = issue_session_headers(session_factory, admin_id)
    for path in (
        "/dashboard",
        "/organizations",
        "/audit",
        "/queue",
        "/settings",
        "/health",
        "/support-requests",
    ):
        assert client.get(BASE + path, headers=tenant_headers).status_code == 401
    for path in (
        "/audit",
        "/integration-health",
        "/outbox-events",
        "/outbox-events/summary",
    ):
        assert client.get("/api/v1" + path, headers=tenant_headers).status_code == 403
    assert (
        client.post(
            BASE + "/session",
            json={
                "email": email,
                "password": PASSWORD,
                "code": totp_code(SECRET, int(time.time()) // 30),
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            BASE + "/organizations",
            headers={"Cookie": headers["Cookie"]},
            json={"legal_name": "Negada", "display_name": "Negada"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            BASE + "/organizations",
            headers={**headers, "X-CSRF-Token": "forjado"},
            json={"legal_name": "Negada", "display_name": "Negada"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/users",
            headers=tenant_headers,
            json={
                "name": "Intruso",
                "email": "intruso@example.test",
                "password": PASSWORD,
                "role": "PLATFORM_OWNER",
            },
        ).status_code
        == 422
    )
    assert_status(client.delete(BASE + "/session", headers=headers), 204)
    assert client.get(BASE + "/me", headers=headers).status_code == 401


@pytest.mark.parametrize(
    "change", ["factor", "mfa_disabled", "password", "inactive", "expiry", "idle"]
)
def test_owner_session_revalidates_security_and_expiration(
    client, session_factory, owner, change
):
    user_id, headers = owner
    with session_factory() as db:
        if change == "factor":
            db.scalar(
                select(AuthFactor).where(AuthFactor.user_id == user_id)
            ).security_version += 1
        if change == "mfa_disabled":
            db.scalar(
                select(AuthFactor).where(AuthFactor.user_id == user_id)
            ).enabled = False
        if change == "password":
            db.get(User, user_id).password_hash = hash_password(
                "Outra frase privada!2026"
            )
        if change == "inactive":
            db.get(User, user_id).active = False
        session = db.scalar(
            select(PlatformSession).where(PlatformSession.user_id == user_id)
        )
        if change == "expiry":
            session.expires_at = session.created_at + timedelta(seconds=1)
            session.created_at -= timedelta(hours=2)
            session.expires_at -= timedelta(hours=2)
        if change == "idle":
            session.last_seen_at -= timedelta(minutes=16)
        db.commit()
    assert client.get(BASE + "/me", headers=headers).status_code == 401
    with session_factory() as db:
        assert (
            db.scalar(
                select(PlatformSession.revoked_at).where(
                    PlatformSession.user_id == user_id
                )
            )
            is not None
        )


def test_two_company_onboarding_mfa_switch_isolation_suspend_and_reactivation(
    client, session_factory, owner, monkeypatch
):
    monkeypatch.setattr(settings, "platform_test_mode", True)
    a, b = (
        create_org(client, owner, "Empresa Aurora fictícia"),
        create_org(client, owner, "Empresa Boreal fictícia"),
    )
    email = f"{uuid.uuid4()}@example.test"
    first, _ = accept_admin(client, owner, a, email)
    accept_admin(client, owner, b, email)
    assert (
        client.post(
            BASE + "/public/invitations/accept",
            json={"token": first["token"], "name": "Replay", "password": PASSWORD},
        ).status_code
        == 400
    )
    for org in (a, b):
        assert_status(
            client.post(
                BASE + f"/organizations/{org['id']}/state",
                headers=owner[1],
                json={"status": "ACTIVE", "reason": REASON},
            ),
            200,
        )
    login = assert_status(
        client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}),
        200,
    )
    assert login["purpose"] == "ENROLL"
    setup = assert_status(
        client.post(
            "/api/v1/auth/mfa/setup", json={"challenge_token": login["challenge_token"]}
        ),
        200,
    )
    secret = parse_qs(urlsplit(setup["provisioning_uri"]).query)["secret"][0]
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={
            "challenge_token": login["challenge_token"],
            "code": totp_code(secret, int(time.time()) // 30),
        },
    )
    user = assert_status(verified, 200)["user"]
    headers_a = {
        "Cookie": f"{settings.session_cookie_name}={verified.cookies[settings.session_cookie_name]}",
        "X-CSRF-Token": verified.headers["X-CSRF-Token"],
    }
    client.cookies.clear()
    context = assert_status(
        client.get("/api/v1/auth/organizations", headers=headers_a), 200
    )
    assert {o["id"] for o in context["organizations"]} == {a["id"], b["id"]}
    customer_a = assert_status(
        client.post(
            "/api/v1/customers",
            headers=headers_a,
            json={
                "name": "Cliente exclusivo Aurora",
                "document": "52998224725",
                "address": "Rua fictícia",
                "city": "Curitiba",
                "state": "PR",
            },
        ),
        201,
    )
    switched = client.post(
        "/api/v1/auth/organizations/switch",
        headers=headers_a,
        json={"organization_id": b["id"]},
    )
    assert_status(switched, 200)
    headers_b = {
        "Cookie": f"{settings.session_cookie_name}={switched.cookies[settings.session_cookie_name]}",
        "X-CSRF-Token": switched.headers["X-CSRF-Token"],
    }
    client.cookies.clear()
    assert headers_a != headers_b
    own_history = client.get(
        "/api/v1/record-history",
        headers=headers_b,
        params={"entity_type": "CUSTOMER", "entity_id": customer_a["id"]},
    )
    assert own_history.status_code == 404
    assert client.get("/api/v1/audit", headers=headers_b).status_code == 403
    assert client.get("/api/v1/customers", headers=headers_a).status_code == 401
    assert (
        client.get(
            f"/api/v1/customers/{customer_a['id']}", headers=headers_b
        ).status_code
        == 404
    )
    customer_b = assert_status(
        client.post(
            "/api/v1/customers",
            headers=headers_b,
            json={
                "name": "Cliente exclusivo Boreal",
                "document": "52998224725",
                "address": "Rua fictícia B",
                "city": "Curitiba",
                "state": "PR",
            },
        ),
        201,
    )
    assert (
        assert_status(client.get("/api/v1/customers", headers=headers_b), 200)["total"]
        == 1
    )
    assert client.get(BASE + "/organizations", headers=headers_b).status_code == 401
    members = assert_status(
        client.get(BASE + f"/organizations/{b['id']}/memberships", headers=owner[1]),
        200,
    )
    assert members[0]["user_id"] == user["id"] and members[0]["role"] == "ADMIN"
    assert (
        client.patch(
            BASE + f"/organizations/{b['id']}/memberships/{members[0]['id']}",
            headers=owner[1],
            json={"role": "CHECKER", "status": "SUSPENDED", "reason": REASON},
        ).status_code
        == 409
    )
    assert_status(
        client.post(
            BASE + f"/organizations/{b['id']}/state",
            headers=owner[1],
            json={"status": "SUSPENDED", "reason": REASON},
        ),
        200,
    )
    assert client.get("/api/v1/customers", headers=headers_b).status_code == 401
    fresh_a = operational_headers(session_factory, uuid.UUID(user["id"]), a["id"])
    assert (
        client.get(f"/api/v1/customers/{customer_b['id']}", headers=fresh_a).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/auth/organizations/switch",
            headers=fresh_a,
            json={"organization_id": b["id"]},
        ).status_code
        == 403
    )
    assert_status(
        client.post(
            BASE + f"/organizations/{b['id']}/state",
            headers=owner[1],
            json={"status": "ACTIVE", "reason": REASON},
        ),
        200,
    )
    assert client.get("/api/v1/customers", headers=headers_b).status_code == 401
    assert_status(
        client.get(
            "/api/v1/customers",
            headers=operational_headers(
                session_factory, uuid.UUID(user["id"]), b["id"]
            ),
        ),
        200,
    )

    # A second explicit ADMIN allows contextual RBAC changes without touching
    # the shared identity or weakening the last-admin invariant.
    accept_admin(client, owner, b, f"backup-{uuid.uuid4()}@example.test")
    fresh_b = operational_headers(session_factory, uuid.UUID(user["id"]), b["id"])
    assert_status(
        client.patch(
            BASE + f"/organizations/{b['id']}/memberships/{members[0]['id']}",
            headers=owner[1],
            json={"role": "CHECKER", "status": "ACTIVE", "reason": REASON},
        ),
        200,
    )
    assert client.get("/api/v1/auth/me", headers=fresh_b).status_code == 401
    restricted_b = operational_headers(session_factory, uuid.UUID(user["id"]), b["id"])
    assert client.get("/api/v1/users", headers=restricted_b).status_code == 403
    preserved_a = operational_headers(session_factory, uuid.UUID(user["id"]), a["id"])
    assert_status(client.get("/api/v1/users", headers=preserved_a), 200)
    assert_status(
        client.put(
            BASE + f"/organizations/{b['id']}",
            headers=owner[1],
            json={
                "legal_name": "Boreal Atualizada Ltda",
                "display_name": "Boreal Atualizada",
            },
        ),
        200,
    )
    assert (
        assert_status(client.get("/api/v1/company-profile", headers=preserved_a), 200)[
            "display_name"
        ]
        == a["display_name"]
    )
    assert (
        client.put(
            BASE + f"/organizations/{b['id']}",
            headers=owner[1],
            json={"legal_name": "Bypass", "display_name": "Bypass", "test_only": False},
        ).status_code
        == 422
    )


def test_test_activation_is_explicit_time_bounded_and_never_a_commercial_license(
    client, session_factory, owner, monkeypatch
):
    org = create_org(client, owner)
    accept_admin(client, owner, org, f"{uuid.uuid4()}@example.test")
    monkeypatch.setattr(settings, "platform_test_mode", False)
    assert (
        client.post(
            BASE + f"/organizations/{org['id']}/state",
            headers=owner[1],
            json={"status": "ACTIVE", "reason": REASON},
        ).status_code
        == 409
    )
    monkeypatch.setattr(settings, "platform_test_mode", True)
    assert (
        client.post(
            BASE + f"/organizations/{org['id']}/state",
            headers=owner[1],
            json={"status": "ACTIVE", "reason": REASON, "test_days": 31},
        ).status_code
        == 422
    )
    assert_status(
        client.post(
            BASE + f"/organizations/{org['id']}/state",
            headers=owner[1],
            json={"status": "ACTIVE", "reason": REASON},
        ),
        200,
    )
    with session_factory() as db:
        user_id = db.scalar(
            select(OrganizationMembership.user_id).where(
                OrganizationMembership.organization_id == uuid.UUID(org["id"])
            )
        )
    headers = operational_headers(session_factory, user_id, org["id"])
    monkeypatch.setattr(settings, "platform_test_mode", False)
    assert client.get("/api/v1/customers", headers=headers).status_code == 401
    monkeypatch.setattr(settings, "platform_test_mode", True)
    fresh = operational_headers(session_factory, user_id, org["id"])
    with session_factory() as db:
        db.get(Organization, uuid.UUID(org["id"])).test_access_expires_at = (
            datetime.now(UTC) - timedelta(seconds=1)
        )
        db.commit()
    assert client.get("/api/v1/customers", headers=fresh).status_code == 401


def test_requests_verified_contact_invitation_revocation_and_append_only_global_audit(
    client, session_factory, owner
):
    assert_status(
        client.put(
            BASE + "/settings",
            headers=owner[1],
            json={
                "registration_open": True,
                "support_contact": "suporte@example.test",
                "reason": REASON,
            },
        ),
        200,
    )
    assert_status(
        client.post(
            BASE + "/public/registrations",
            json={
                "legal_name": "Solicitante fictícia",
                "display_name": "Empresa solicitante",
                "email": "contato@example.test",
            },
        ),
        409,
    )
    assert (
        assert_status(client.get(BASE + "/public/status"), 200)["registration_open"]
        is False
    )
    assert (
        assert_status(client.get(BASE + "/registrations", headers=owner[1]), 200) == []
    )
    with session_factory() as db:
        db.add(
            RegistrationRequest(
                legal_name="Solicitante fictícia",
                display_name="Empresa solicitante",
                email="contato@example.test",
            )
        )
        db.commit()
    row = assert_status(client.get(BASE + "/registrations", headers=owner[1]), 200)[0]
    assert row["status"] == "UNVERIFIED" and "verification_hash" not in row
    assert (
        client.post(
            BASE + f"/registrations/{row['id']}/decision?approve=true",
            headers=owner[1],
            json={"reason": REASON},
        ).status_code
        == 409
    )
    issued = assert_status(
        client.post(
            BASE + f"/registrations/{row['id']}/verification",
            headers=owner[1],
            json={"reason": REASON},
        ),
        200,
    )
    assert_status(
        client.post(
            BASE + "/public/registrations/verify", json={"token": issued["token"]}
        ),
        200,
    )
    assert (
        client.post(
            BASE + "/public/registrations/verify", json={"token": issued["token"]}
        ).status_code
        == 400
    )
    approved = assert_status(
        client.post(
            BASE + f"/registrations/{row['id']}/decision?approve=true",
            headers=owner[1],
            json={"reason": REASON},
        ),
        200,
    )
    assert_status(
        client.post(
            BASE + f"/invitations/{approved['invitation']['id']}/revoke",
            headers=owner[1],
            json={"reason": REASON},
        ),
        200,
    )
    assert (
        client.post(
            BASE + "/public/invitations/accept",
            json={
                "token": approved["invitation"]["token"],
                "name": "Recusado",
                "password": PASSWORD,
            },
        ).status_code
        == 400
    )
    events = assert_status(client.get(BASE + "/audit", headers=owner[1]), 200)
    assert {event["action"] for event in events} >= {
        "PLATFORM_LOGIN",
        "CONTACT_VERIFIED",
        "REGISTRATION_APPROVED",
        "INVITATION_REVOKED",
    }
    assert all("token" not in event and "payload" not in event for event in events)
    with session_factory() as db:
        for statement in (
            "UPDATE platform_audit_events SET reason='alterado'",
            "DELETE FROM platform_audit_events",
            "TRUNCATE platform_audit_events",
        ):
            with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
                db.execute(text(statement))
        assert db.scalar(select(PlatformAuditEvent.id)) is not None


def test_technical_retry_requires_independent_scoped_expiring_one_time_approval(
    client, session_factory, owner, monkeypatch
):
    from app.modules.platform.models import SupportAuthorization
    from scripts.seed_demo import seed_database

    monkeypatch.setattr(settings, "platform_test_mode", True)
    a, b = (
        create_org(client, owner, "Suporte Aurora"),
        create_org(client, owner, "Suporte Boreal"),
    )
    email = f"{uuid.uuid4()}@example.test"
    for org in (a, b):
        accept_admin(client, owner, org, email)
        assert_status(
            client.post(
                BASE + f"/organizations/{org['id']}/state",
                headers=owner[1],
                json={"status": "ACTIVE", "reason": REASON},
            ),
            200,
        )
    with session_factory() as db:
        user_id = db.scalar(
            select(OrganizationMembership.user_id).where(
                OrganizationMembership.organization_id == uuid.UUID(a["id"])
            )
        )
        bind_organization(db, uuid.UUID(a["id"]))
        seed_database(db, prefix="Suporte Aurora ")
        event = db.scalar(select(OutboxEvent).limit(1))
        assert event is not None
        event.status = "TERMINAL"
        event_id = str(event.id)
        db.commit()
    tenant_a = operational_headers(session_factory, user_id, a["id"])
    tenant_b = operational_headers(session_factory, user_id, b["id"])
    events = assert_status(client.get(BASE + "/queue", headers=owner[1]), 200)
    with session_factory() as db:
        assert (
            db.scalar(
                select(PlatformAuditEvent.id).where(
                    PlatformAuditEvent.action == "PLATFORM_QUEUE_VIEWED",
                    PlatformAuditEvent.actor_id == owner[0],
                )
            )
            is not None
        )
    assert set(events[0]) == {
        "id",
        "organization_id",
        "status",
        "attempt_count",
        "next_attempt_at",
        "last_error_code",
    }
    assert (
        client.post(
            BASE + "/support-requests",
            headers=owner[1],
            json={"organization_id": b["id"], "event_id": event_id, "reason": REASON},
        ).status_code
        == 404
    )
    request = assert_status(
        client.post(
            BASE + "/support-requests",
            headers=owner[1],
            json={"organization_id": a["id"], "event_id": event_id, "reason": REASON},
        ),
        201,
    )
    identity = request["id"]
    # Explicit operational membership still cannot authorize self-intervention.
    with session_factory() as db:
        db.add(
            OrganizationMembership(
                organization_id=uuid.UUID(a["id"]),
                user_id=owner[0],
                role="ADMIN",
                status="ACTIVE",
            )
        )
        db.commit()
    owner_tenant = operational_headers(session_factory, owner[0], a["id"])
    assert (
        client.post(
            f"/api/v1/support-authorizations/{identity}/decision",
            headers=owner_tenant,
            json={"approve": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            BASE + f"/support-requests/{identity}/execute", headers=owner[1]
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/support-authorizations/{identity}/decision",
            headers=tenant_b,
            json={"approve": True},
        ).status_code
        == 404
    )
    assert_status(
        client.post(
            f"/api/v1/support-authorizations/{identity}/decision",
            headers=tenant_a,
            json={"approve": True},
        ),
        200,
    )
    assert_status(
        client.post(
            f"/api/v1/support-authorizations/{identity}/decision",
            headers=tenant_a,
            json={"approve": False},
        ),
        200,
    )
    assert (
        client.post(
            BASE + f"/support-requests/{identity}/execute", headers=owner[1]
        ).status_code
        == 403
    )
    expired = assert_status(
        client.post(
            BASE + "/support-requests",
            headers=owner[1],
            json={"organization_id": a["id"], "event_id": event_id, "reason": REASON},
        ),
        201,
    )
    assert_status(
        client.post(
            f"/api/v1/support-authorizations/{expired['id']}/decision",
            headers=tenant_a,
            json={"approve": True},
        ),
        200,
    )
    with session_factory() as db:
        authorization = db.get(SupportAuthorization, uuid.UUID(expired["id"]))
        now = datetime.now(UTC)
        authorization.created_at = now - timedelta(hours=1)
        authorization.expires_at = now - timedelta(seconds=1)
        db.commit()
    assert (
        client.post(
            BASE + f"/support-requests/{expired['id']}/execute", headers=owner[1]
        ).status_code
        == 403
    )
    request = assert_status(
        client.post(
            BASE + "/support-requests",
            headers=owner[1],
            json={
                "organization_id": a["id"],
                "event_id": event_id,
                "reason": REASON,
                "minutes": 60,
            },
        ),
        201,
    )
    identity = request["id"]
    assert_status(
        client.post(
            f"/api/v1/support-authorizations/{identity}/decision",
            headers=tenant_a,
            json={"approve": True},
        ),
        200,
    )
    assert_status(
        client.post(BASE + f"/support-requests/{identity}/execute", headers=owner[1]),
        200,
    )
    assert (
        client.post(
            BASE + f"/support-requests/{identity}/execute", headers=owner[1]
        ).status_code
        == 403
    )
    with session_factory() as db:
        assert db.get(OutboxEvent, uuid.UUID(event_id)).status == "PENDING"
        assert db.get(SupportAuthorization, uuid.UUID(identity)).status == "CONSUMED"
        actual_actor = db.scalar(
            select(PlatformAuditEvent.actor_id).where(
                PlatformAuditEvent.action == "SUPPORT_OUTBOX_RETRIED",
                PlatformAuditEvent.target_id == uuid.UUID(identity),
            )
        )
        assert actual_actor == owner[0]


@pytest.mark.parametrize("invalid", ["unknown_identity", "password", "mfa"])
def test_platform_login_rejects_invalid_credentials_without_issuing_a_session(
    client, session_factory, owner, invalid
):
    with session_factory() as db:
        email = db.get(User, owner[0]).email
        before = len(db.scalars(select(PlatformSession.id)).all())
    payload = {"email": email, "password": PASSWORD, "code": "invalid-second-factor"}
    if invalid == "unknown_identity":
        payload["email"] = "unknown-platform@example.test"
    if invalid == "password":
        payload["password"] = "Outra frase incorreta!2026"
    response = client.post(BASE + "/session", json=payload)
    assert (
        response.status_code == 401
        and response.json()["code"] == "AUTH_INVALID_CREDENTIALS"
    ), response.text
    assert "loadx_platform_session" not in response.cookies
    with session_factory() as db:
        assert len(db.scalars(select(PlatformSession.id)).all()) == before


def test_company_admin_cannot_issue_and_can_only_manage_own_invitations(
    client, session_factory, owner, monkeypatch
):
    monkeypatch.setattr(settings, "platform_test_mode", True)
    a, b = (
        create_org(client, owner, "Convites Aurora"),
        create_org(client, owner, "Convites Boreal"),
    )
    email = f"{uuid.uuid4()}@example.test"
    for org in (a, b):
        accept_admin(client, owner, org, email)
        assert_status(
            client.post(
                BASE + f"/organizations/{org['id']}/state",
                headers=owner[1],
                json={"status": "ACTIVE", "reason": REASON},
            ),
            200,
        )
    with session_factory() as db:
        user_id = db.scalar(
            select(OrganizationMembership.user_id).where(
                OrganizationMembership.organization_id == uuid.UUID(a["id"])
            )
        )
    headers_a = operational_headers(session_factory, user_id, a["id"])
    headers_b = operational_headers(session_factory, user_id, b["id"])
    request = {
        "email": "convidado-local@example.test",
        "role": "CHECKER",
        "reason": REASON,
    }
    blocked = assert_status(
        client.post(
            "/api/v1/organization-invitations", headers=headers_a, json=request
        ),
        403,
    )
    assert blocked["code"] == "INVITATION_PLATFORM_ONLY"
    issued = assert_status(
        client.post(
            BASE + f"/organizations/{a['id']}/invitations",
            headers=owner[1],
            json=request,
        ),
        201,
    )
    assert (
        client.post(
            "/api/v1/organization-invitations",
            headers=headers_a,
            json={**request, "organization_id": b["id"]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/organization-invitations",
            headers=headers_a,
            json={**request, "role": "PLATFORM_OWNER"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organization-invitations/{issued['id']}/revoke",
            headers=headers_b,
            json={"reason": REASON},
        ).status_code
        == 404
    )
    rows_b = assert_status(
        client.get("/api/v1/organization-invitations", headers=headers_b), 200
    )
    assert issued["id"] not in {row["id"] for row in rows_b}
    assert_status(
        client.post(
            f"/api/v1/organization-invitations/{issued['id']}/revoke",
            headers=headers_a,
            json={"reason": REASON},
        ),
        200,
    )
    assert (
        client.post(
            BASE + "/public/invitations/accept",
            json={
                "token": issued["token"],
                "name": "Replay negado",
                "password": PASSWORD,
            },
        ).status_code
        == 400
    )
