from datetime import UTC, datetime, timedelta

"""Real A/B operational flows, contextual permissions and hostile foreign IDs."""

import uuid

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.database.tenancy import bind_organization
from app.modules.auth.sessions import AuthSessionService
from app.modules.customers.models import Customer
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.users.models import User
from tests.integration.audit_fixture import execute_audit_fixture_cleanup


@pytest.fixture
def runtime_factory(committed_session_factory, client):
    from app.database.session import get_db
    from app.main import app

    previous = app.dependency_overrides[get_db]

    def override():
        with committed_session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        yield committed_session_factory
    finally:
        app.dependency_overrides[get_db] = previous


@pytest.fixture
def ab(runtime_factory):
    from app.modules.deliveries.models import Delivery, Trip
    from app.modules.drivers.models import Driver
    from app.modules.load_planning.models import LoadPlan
    from app.modules.loading.models import LoadingSession
    from app.modules.notifications.models import OperationalNotification
    from app.modules.occurrences.models import Occurrence
    from app.modules.orders.models import Order
    from app.modules.products.models import Product
    from app.modules.trucks.models import Truck
    from scripts.provision_test_organizations import provision

    run_id = uuid.uuid4()
    email = f"{uuid.uuid4()}@example.test"
    companies = [
        ("Homolog A", email, "Teste-contextual!2026"),
        ("Homolog B", email, "Teste-contextual!2026"),
    ]
    result = provision(runtime_factory, run_id, companies, seed=True)
    assert provision(runtime_factory, run_id, companies) == [
        {key: value for key, value in row.items() if key != "totals"} for row in result
    ]
    ids = (
        uuid.UUID(result[0]["organization_id"]),
        uuid.UUID(result[1]["organization_id"]),
        uuid.UUID(result[0]["user_id"]),
    )
    datasets = []
    for org, row in zip(ids[:2], result):
        assert row["totals"]["trips"] == 4
        with runtime_factory() as db:
            bind_organization(db, org)
            models = {
                "customers": Customer,
                "products": Product,
                "trucks": Truck,
                "drivers": Driver,
                "orders": Order,
                "load-plans": LoadPlan,
                "loading-sessions": LoadingSession,
                "trips": Trip,
                "deliveries": Delivery,
                "occurrences": Occurrence,
                "notifications": OperationalNotification,
            }
            data = {
                resource: {str(value) for value in db.scalars(select(model.id)).all()}
                for resource, model in models.items()
            }
            data["report_plan"] = str(db.scalar(select(Trip.load_plan_id)))
            data["customer"] = next(iter(data["customers"]))
            data["ready_order"] = str(
                db.scalar(select(Order.id).where(Order.status == "READY"))
            )
            data["draft_order"] = str(
                db.scalar(select(Order.id).where(Order.status == "DRAFT"))
            )
            datasets.append(data)
    try:
        yield ids, datasets
    finally:
        from sqlalchemy import delete, text

        with runtime_factory() as db:
            execute_audit_fixture_cleanup(
                db,
                text(
                    "TRUNCATE customers, products, trucks, drivers, users, access_profiles CASCADE"
                ),
            )
            db.execute(delete(Organization).where(Organization.id.in_(ids[:2])))
            db.commit()


def headers_for(runtime_factory, user_id, organization_id):
    with runtime_factory() as db:
        sessions = AuthSessionService(db)
        issued = sessions.create_session(user_id)
        if issued.auth_session.active_organization_id != organization_id:
            issued = sessions.replace_organization_context(
                issued.token, issued.csrf_token, organization_id
            )
        return {
            "Cookie": f"{settings.session_cookie_name}={issued.token}",
            "X-CSRF-Token": issued.csrf_token,
        }


def test_both_organizations_execute_the_complete_operational_seed_and_isolate_reads(
    client, runtime_factory, ab
):
    (a, b, user), datasets = ab
    for index, org in enumerate((a, b)):
        headers = headers_for(runtime_factory, user, org)
        response = client.get("/api/v1/customers", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 8
        assert all(
            row["name"].startswith(f"Homolog {'AB'[index]} ")
            for row in response.json()["items"]
        )
        foreign = datasets[1 - index]["customer"]
        assert (
            client.get(f"/api/v1/customers/{foreign}", headers=headers).status_code
            == 404
        )
        for resource in (
            "products",
            "trucks",
            "drivers",
            "orders",
            "load-plans",
            "loading-sessions",
            "trips",
            "deliveries",
            "notifications",
            "outbox-events",
            "audit",
        ):
            response = client.get(f"/api/v1/{resource}", headers=headers)
            assert response.status_code == (
                403 if resource in {"audit", "outbox-events"} else 200
            ), (resource, response.text)
        response = client.get("/api/v1/company-profile", headers=headers)
        assert response.status_code == 200 and response.json()["id"] == str(org)


@pytest.mark.parametrize(
    "operation",
    [
        "resources-reports",
        "notifications-search",
        "loxi",
        "optimization",
        "attachments",
        "imports",
        "company",
        "external",
        "worker",
    ],
)
def test_contextual_operations_exports_integrations_and_foreign_ids(
    client, runtime_factory, ab, operation
):
    import base64

    from app.integrations.evidence_storage import FakeEvidenceStorage
    from app.main import app
    from app.modules.attachments.router import get_attachment_storage
    from tests.unit.test_evidence_storage import image_base64

    (a, b, user), datasets = ab
    storage = FakeEvidenceStorage()
    app.dependency_overrides[get_attachment_storage] = lambda: storage
    for index, org in enumerate((a, b)):
        own, foreign = datasets[index], datasets[1 - index]
        headers = headers_for(runtime_factory, user, org)
        other_headers = headers_for(runtime_factory, user, (a, b)[1 - index])
        if operation == "resources-reports":
            for resource in (
                "products",
                "drivers",
                "trucks",
                "orders",
                "load-plans",
                "loading-sessions",
                "trips",
            ):
                response = client.get(
                    f"/api/v1/{resource}/{next(iter(foreign[resource]))}",
                    headers=headers,
                )
                assert response.status_code == 404, (resource, response.text)
            response = client.patch(
                f"/api/v1/customers/{foreign['customer']}",
                headers=headers,
                json={"name": "Acesso cruzado proibido"},
            )
            assert response.status_code == 404
            for resource in ("load-plans", "trips"):
                own_id, foreign_id = (
                    next(iter(own[resource])),
                    next(iter(foreign[resource])),
                )
                if resource == "load-plans":
                    own_id = own["report_plan"]
                response = client.get(
                    f"/api/v1/reports/{resource}/{own_id}", headers=headers
                )
                assert response.status_code == 200 and response.content.startswith(
                    b"%PDF"
                ), response.text
                assert (
                    client.get(
                        f"/api/v1/reports/{resource}/{foreign_id}", headers=headers
                    ).status_code
                    == 404
                )
            response = client.get(
                "/api/v1/reports/management-summary",
                headers=headers,
                params={
                    "start": (datetime.now(UTC) - timedelta(days=2)).isoformat(),
                    "end": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
                },
            )
            assert (
                response.status_code == 200 and response.json()["trips_created"] == 4
            ), response.text
        if operation == "notifications-search":
            response = client.get("/api/v1/notifications", headers=headers)
            assert {item["id"] for item in response.json()["items"]} <= own[
                "notifications"
            ]
            foreign_notification = next(iter(foreign["notifications"]))
            assert (
                client.post(
                    f"/api/v1/notifications/{foreign_notification}/read",
                    headers=headers,
                ).status_code
                == 404
            )
            response = client.get(
                "/api/v1/search",
                headers=headers,
                params={"search": f"Homolog {'AB'[1 - index]}"},
            )
            assert response.status_code == 200 and response.json()["results"] == [], (
                response.text
            )
        if operation == "loxi":
            foreign_plan = next(iter(foreign["load-plans"]))
            response = client.post(
                "/api/v1/assistant/messages",
                headers=headers,
                json={"message": "Explique este planejamento", "plan_id": foreign_plan},
            )
            assert response.status_code == 404, response.text
            own_plan = next(iter(own["load-plans"]))
            response = client.post(
                "/api/v1/assistant/messages",
                headers=headers,
                json={"message": "Explique este planejamento", "plan_id": own_plan},
            )
            assert response.status_code == 200 and foreign_plan not in response.text, (
                response.text
            )
        if operation == "optimization":
            # Optimization may consume only the selected organization's ready orders.
            response = client.post(
                "/api/v1/load-distributions/optimize",
                headers=headers,
                json={"order_ids": [foreign["ready_order"]]},
            )
            assert response.status_code == 404, response.text
            response = client.post(
                "/api/v1/load-distributions/optimize",
                headers=headers,
                json={"order_ids": [own["ready_order"]]},
            )
            assert response.status_code == 201, response.text
            distribution = response.json()["id"]
            other_headers = headers_for(runtime_factory, user, (a, b)[1 - index])
            assert (
                client.get(
                    f"/api/v1/load-distributions/{distribution}", headers=other_headers
                ).status_code
                == 404
            )
        if operation == "attachments":
            # Attachments validate their parent and their bytes in the same scope.
            body = {"event_id": str(uuid.uuid4()), "content_base64": image_base64()}
            own_order, foreign_order = (
                next(iter(own["orders"])),
                next(iter(foreign["orders"])),
            )
            response = client.post(
                f"/api/v1/attachments/orders/{own_order}", headers=headers, json=body
            )
            assert response.status_code == 200, response.text
            assert (
                client.get(
                    f"/api/v1/attachments/orders/{foreign_order}", headers=headers
                ).status_code
                == 404
            )
        if operation == "imports":
            # CSV imports reuse domain writers; no payload may select another tenant.
            from scripts.seed_demo import synthetic_cpf

            csv = f"name,document,address,city,state\nImportado {'AB'[index]},{synthetic_cpf(990)},Rua ficticia,Curitiba,PR\n"
            payload = {
                "file_name": "fixture.csv",
                "content_base64": base64.b64encode(csv.encode()).decode(),
            }
            response = client.post(
                "/api/v1/registration-imports/customers/preview",
                headers=headers,
                json=payload,
            )
            assert response.status_code == 200 and response.json()["can_confirm"], (
                response.text
            )
            response = client.post(
                "/api/v1/registration-imports/customers/confirm",
                headers=headers,
                json={
                    **payload,
                    "event_id": str(uuid.uuid4()),
                    "preview_sha256": response.json()["sha256"],
                },
            )
            assert response.status_code == 200, response.text
            import_id = response.json()["id"]
            assert (
                client.get(
                    f"/api/v1/registration-imports/{import_id}", headers=other_headers
                ).status_code
                == 404
            )
        if operation == "company":
            # Persist an institutional update and prove the other company is unchanged.
            response = client.put(
                "/api/v1/company-profile",
                headers=headers,
                json={
                    "legal_name": f"Homolog {'AB'[index]}",
                    "display_name": f"Homolog {'AB'[index]}",
                },
            )
            assert response.status_code == 200 and response.json()["id"] == str(org), (
                response.text
            )

        if operation == "external":
            import hashlib
            import hmac
            import json
            import secrets

            from pydantic import SecretBytes

            from app.integrations.external_commands import (
                BoundExternalActorResolver,
                HmacExternalAuthenticator,
                TrustedIntegration,
            )
            from app.modules.deliveries.models import Delivery
            from app.modules.external_commands.errors import ExternalCommandError
            from app.modules.external_commands.schemas import CommandName
            from app.modules.external_commands.service import ExternalCommandService

            with runtime_factory() as db:
                bind_organization(db, org)
                own_delivery = db.scalar(
                    select(Delivery.id).where(Delivery.status == "IN_DELIVERY")
                )
            target_org = (a, b)[1 - index]
            with runtime_factory() as db:
                bind_organization(db, target_org)
                foreign_delivery = db.scalar(
                    select(Delivery.id).where(Delivery.status == "IN_DELIVERY")
                )
            key = secrets.token_bytes(32)
            service = ExternalCommandService(
                runtime_factory,
                HmacExternalAuthenticator(
                    TrustedIntegration(
                        "ab-test", frozenset(CommandName), organization_id=org
                    ),
                    SecretBytes(key),
                ),
                BoundExternalActorResolver({(org, "ab-test", "operator"): user}),
            )
            now = datetime.now(UTC)

            def signed(target, now=now, key=key):
                body = json.dumps(
                    {
                        "version": 1,
                        "event_id": str(uuid.uuid4()),
                        "subject": "operator",
                        "command": "FINISH_DELIVERY",
                        "target_id": str(target),
                        "issued_at": now.isoformat(),
                        "expires_at": (now + timedelta(minutes=5)).isoformat(),
                    }
                ).encode()
                return body, hmac.new(key, body, hashlib.sha256).hexdigest()

            body, signature = signed(own_delivery)
            assert service.process(body, signature).duplicate is False
            assert service.process(body, signature).duplicate is True
            with pytest.raises(ExternalCommandError, match="EXTERNAL_DOMAIN_REJECTED"):
                service.process(*signed(foreign_delivery))
        if operation == "worker" and index == 0:
            from app.modules.deliveries.models import Trip
            from app.modules.drivers.models import Driver
            from app.modules.notifications.models import OperationalNotification
            from app.modules.notifications.outbox_models import OutboxEvent
            from app.modules.notifications.worker import process_one

            with runtime_factory() as db:
                bind_organization(db, b)
                for number, driver in enumerate(db.scalars(select(Driver)).all()):
                    driver.phone = f"2198000{number:04d}"
                db.commit()
            with runtime_factory() as db:
                rows = db.execute(
                    select(
                        OutboxEvent.idempotency_key,
                        OutboxEvent.organization_id,
                        Driver.phone,
                        Trip.id,
                    )
                    .join(
                        OperationalNotification,
                        OperationalNotification.id == OutboxEvent.notification_id,
                    )
                    .join(
                        Driver, Driver.id == OperationalNotification.recipient_driver_id
                    )
                    .join(Trip, Trip.id == OperationalNotification.trip_id)
                ).all()
                expected = {row[0]: row[1:] for row in rows}
            calls = []

            class Transport:
                def __init__(self, expected, calls):
                    self.expected = expected
                    self.calls = calls

                def send(self, envelope):
                    owner, phone, trip = self.expected[envelope.idempotency_key]
                    assert (
                        envelope.recipient_phone == phone
                        and str(trip) in envelope.content
                    )
                    self.calls.append(owner)

            for _ in expected:
                assert process_one(runtime_factory, Transport(expected, calls))
            assert len(calls) == len(expected) and set(calls) == {a, b}
            assert process_one(runtime_factory, Transport(expected, calls)) is False


def test_membership_role_and_session_rotation_are_authoritative(
    client, runtime_factory, ab
):
    (a, b, user), _ = ab
    b_admin = headers_for(runtime_factory, user, b)
    blocked = client.patch(
        f"/api/v1/users/{user}", headers=b_admin, json={"role": "CHECKER"}
    )
    assert (
        blocked.status_code == 409
        and blocked.json()["code"] == "USER_LAST_ACTIVE_ADMIN_REQUIRED"
    )
    backup = client.post(
        "/api/v1/users",
        headers=b_admin,
        json={
            "name": "Administrador reserva fictício",
            "email": f"{uuid.uuid4()}@example.test",
            "password": "Administrador-reserva!2026",
            "role": "ADMIN",
            "active": True,
        },
    )
    assert backup.status_code == 201, backup.text
    backup_id = uuid.UUID(backup.json()["id"])
    changed = client.patch(
        f"/api/v1/users/{user}", headers=b_admin, json={"role": "CHECKER"}
    )
    assert changed.status_code == 200 and changed.json()["role"] == "CHECKER", (
        changed.text
    )
    assert client.get("/api/v1/auth/me", headers=b_admin).status_code == 401
    a_headers = headers_for(runtime_factory, user, a)
    assert client.get("/api/v1/users", headers=a_headers).status_code == 200
    result = client.post(
        "/api/v1/auth/organizations/switch",
        headers=a_headers,
        json={"organization_id": str(b)},
    )
    assert result.status_code == 200, result.text
    rotated = {
        "Cookie": f"{settings.session_cookie_name}={result.cookies.get(settings.session_cookie_name)}",
        "X-CSRF-Token": result.headers["X-CSRF-Token"],
    }
    assert client.get("/api/v1/auth/me", headers=rotated).json()["role"] == "CHECKER"
    assert client.get("/api/v1/users", headers=rotated).status_code == 403
    assert client.get("/api/v1/auth/me", headers=a_headers).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/organizations/switch",
            headers=rotated,
            json={"organization_id": str(uuid.uuid4())},
        ).status_code
        == 403
    )
    backup_headers = headers_for(runtime_factory, backup_id, b)
    profile = client.post(
        "/api/v1/access-profiles",
        headers=backup_headers,
        json={
            "name": "Consulta B fictícia",
            "description": "Perfil exclusivo B",
            "active": True,
            "permissions": ["loadx.trucks.read"],
        },
    )
    assert profile.status_code == 201, profile.text
    profile_id = profile.json()["id"]
    a_current = headers_for(runtime_factory, user, a)
    assert (
        client.get(
            f"/api/v1/access-profiles/{profile_id}", headers=a_current
        ).status_code
        == 404
    )
    changed = client.patch(
        f"/api/v1/users/{user}",
        headers=backup_headers,
        json={"role": "CUSTOM", "custom_profile_id": profile_id},
    )
    assert changed.status_code == 200, changed.text
    custom_headers = headers_for(runtime_factory, user, b)
    account = client.get("/api/v1/auth/me", headers=custom_headers).json()
    assert account["role"] == "CUSTOM" and account["permissions"] == [
        "loadx.trucks.read"
    ]
    assert client.get("/api/v1/trucks", headers=custom_headers).status_code == 200
    assert client.get("/api/v1/products", headers=custom_headers).status_code == 403
    changed = client.patch(
        f"/api/v1/access-profiles/{profile_id}",
        headers=backup_headers,
        json={
            "name": "Consulta B fictícia",
            "description": "Perfil exclusivo B",
            "active": True,
            "permissions": ["loadx.products.read"],
            "version": 1,
        },
    )
    assert changed.status_code == 200, changed.text
    assert client.get("/api/v1/auth/me", headers=custom_headers).status_code == 401
    refreshed = headers_for(runtime_factory, user, b)
    assert client.get("/api/v1/trucks", headers=refreshed).status_code == 403
    assert client.get("/api/v1/products", headers=refreshed).status_code == 200
    assert (
        client.get(
            "/api/v1/auth/me", headers=headers_for(runtime_factory, user, a)
        ).json()["role"]
        == "ADMIN"
    )
    with runtime_factory() as db:
        assert db.get(User, user).role == "ADMIN"
        member = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == user,
                OrganizationMembership.organization_id == b,
            )
        )
        member.status = "SUSPENDED"
        db.commit()
    assert client.get("/api/v1/auth/me", headers=refreshed).status_code == 401


def test_bound_session_cannot_change_organization_or_mutate_foreign_rows(
    runtime_factory, ab
):
    from sqlalchemy import update

    from app.core.exceptions import ApiError

    (a, b, _), datasets = ab
    foreign = uuid.UUID(datasets[1]["customer"])
    with runtime_factory() as db:
        cached = db.get(Customer, foreign)
        assert cached is not None
        bind_organization(db, a)
        assert db.get(Customer, foreign) is None
        assert (
            db.execute(
                update(Customer).where(Customer.id == foreign).values(name="Invasão")
            ).rowcount
            == 0
        )
        with pytest.raises(ApiError) as denied:
            bind_organization(db, b)
        assert denied.value.status_code == 403


def test_new_company_member_can_be_suspended_and_reactivated_without_global_identity_changes(
    client, runtime_factory
):
    from sqlalchemy import delete, text

    from scripts.provision_test_organizations import provision

    email = f"{uuid.uuid4()}@example.test"
    result = provision(
        runtime_factory,
        uuid.uuid4(),
        [
            ("Ativação A", email, "Ativacao-segura!2026"),
            ("Ativação B", email, "Ativacao-segura!2026"),
        ],
    )
    a, b = (uuid.UUID(row["organization_id"]) for row in result)
    admin = uuid.UUID(result[0]["user_id"])
    try:
        headers = headers_for(runtime_factory, admin, b)
        payload = {
            "name": "Conta fictícia suspensa em B",
            "email": f"{uuid.uuid4()}@example.test",
            "password": "Conta-suspensa!2026",
            "role": "CHECKER",
            "active": False,
        }
        response = client.post("/api/v1/users", headers=headers, json=payload)
        assert response.status_code == 201 and response.json()["active"] is False, (
            response.text
        )
        identity = response.json()["id"]
        credentials = {"email": payload["email"], "password": payload["password"]}
        assert client.post("/api/v1/auth/login", json=credentials).status_code == 401
        activated = client.patch(
            f"/api/v1/users/{identity}", headers=headers, json={"active": True}
        )
        assert activated.status_code == 200 and activated.json()["active"] is True, (
            activated.text
        )
        login = client.post("/api/v1/auth/login", json=credentials)
        assert login.status_code == 200 and login.json()["role"] == "CHECKER", (
            login.text
        )
        token = login.cookies[settings.session_cookie_name]
        own_headers = {"Cookie": f"{settings.session_cookie_name}={token}"}
        assert client.get("/api/v1/auth/organizations", headers=own_headers).json()[
            "active_organization_id"
        ] == str(b)
        assert (
            client.get(
                f"/api/v1/users/{identity}",
                headers=headers_for(runtime_factory, admin, a),
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/users/{identity}", headers=headers, json={"active": False}
            ).status_code
            == 200
        )
        assert client.get("/api/v1/auth/me", headers=own_headers).status_code == 401
        with runtime_factory() as db:
            assert db.get(User, uuid.UUID(identity)).active is True
    finally:
        with runtime_factory() as db:
            execute_audit_fixture_cleanup(
                db,
                text(
                    "TRUNCATE customers, products, trucks, drivers, users, access_profiles CASCADE"
                ),
            )
            db.execute(delete(Organization).where(Organization.id.in_((a, b))))
            db.commit()
