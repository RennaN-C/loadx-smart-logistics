import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.modules.drivers.schemas import DriverCreate
from app.modules.drivers.service import DriverService
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from app.modules.users.service import UserService
from tests.integration.auth_helpers import issue_session_headers

SessionFactory = Callable[[], Session]


def create_user_in_db(
    session_factory: SessionFactory,
    email: str,
    role: str = "ADMIN",
    active: bool = True,
) -> User:
    db = session_factory()
    try:
        return UserService(db).create_user(
            UserCreate(
                name="Usuário de Teste",
                email=email,
                password="senha-local-segura",
                role=role,
                active=active,
            )
        )
    finally:
        db.close()


def authorization_headers(
    session_factory: SessionFactory,
    user: User,
) -> dict[str, str]:
    return issue_session_headers(session_factory, user.id)


@pytest.fixture
def admin_user(session_factory: SessionFactory) -> User:
    return create_user_in_db(session_factory, "admin@example.test")


@pytest.fixture
def admin_headers(
    session_factory: SessionFactory,
    admin_user: User,
) -> dict[str, str]:
    return authorization_headers(session_factory, admin_user)


def make_user_payload(
    email: str = "USER@EXAMPLE.TEST",
    role: str = "checker",
) -> dict[str, object]:
    return {
        "name": "Usuário Local",
        "email": email,
        "password": "senha-local-segura",
        "role": role,
    }


def create_driver_in_db(session_factory: SessionFactory):
    db = session_factory()
    try:
        return DriverService(db).create_driver(
            DriverCreate(
                name="Motorista de Teste",
                document="12345678909",
                phone="11900000000",
                license_number="12345678900",
                license_category="D",
                active=True,
            )
        )
    finally:
        db.close()


def test_create_user_returns_public_resource(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["id"]
    assert body["email"] == "user@example.test"
    assert body["role"] == "CHECKER"
    assert body["active"] is True
    assert "password" not in body
    assert "password_hash" not in body


def test_list_users_returns_created_items(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    create_response = client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )

    response = client.get("/api/v1/users", headers=admin_headers)

    assert response.status_code == 200
    created_id = create_response.json()["id"]
    body = response.json()
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert body["total"] >= 2
    assert body["total_pages"] == 1
    created_user = next(user for user in body["items"] if user["id"] == created_id)
    assert set(created_user) == {
        "id",
        "name",
        "email",
        "driver_id",
        "driver_name",
        "custom_profile_id",
        "custom_profile_name",
        "role",
        "active",
        "created_at",
    }
    assert created_user["email"] == "user@example.test"
    assert created_user["driver_id"] is None


def test_list_users_paginates_and_rejects_page_size_above_limit(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )

    first_page = client.get(
        "/api/v1/users?page=1&page_size=1&sort_order=asc",
        headers=admin_headers,
    )
    second_page = client.get(
        "/api/v1/users?page=2&page_size=1&sort_order=asc",
        headers=admin_headers,
    )
    invalid_page_size = client.get(
        "/api/v1/users?page_size=101",
        headers=admin_headers,
    )

    assert first_page.status_code == 200
    assert second_page.status_code == 200
    assert first_page.json()["items"][0]["id"] != second_page.json()["items"][0]["id"]
    assert invalid_page_size.status_code == 422


def test_get_user_by_id_returns_created_item(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    create_response = client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )
    user_id = create_response.json()["id"]

    response = client.get(f"/api/v1/users/{user_id}", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["email"] == "user@example.test"


def test_get_user_returns_standard_error_when_not_found(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    response = client.get(
        f"/api/v1/users/{uuid.uuid4()}",
        headers=admin_headers,
    )

    assert response.status_code == 404
    assert response.json() == {
        "code": "USER_NOT_FOUND",
        "message": "Usuário não encontrado.",
        "details": [{"field": "id"}],
    }


def test_get_user_returns_standard_validation_error_for_invalid_uuid(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    response = client.get(
        "/api/v1/users/invalid-uuid",
        headers=admin_headers,
    )

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"code", "message", "details"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "Os dados informados são inválidos."
    assert body["details"][0]["field"] == "user_id"


def test_patch_user_updates_only_sent_fields(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    create_response = client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )
    user_id = create_response.json()["id"]

    response = client.patch(
        f"/api/v1/users/{user_id}",
        json={
            "email": "MANAGER@EXAMPLE.TEST",
            "role": "logistics_manager",
            "active": False,
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "manager@example.test"
    assert body["role"] == "LOGISTICS_MANAGER"
    assert body["active"] is False
    assert "password_hash" not in body


def test_patch_user_rejects_null_required_field_with_standard_error(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    create_response = client.post(
        "/api/v1/users",
        json=make_user_payload(),
        headers=admin_headers,
    )
    user_id = create_response.json()["id"]

    response = client.patch(
        f"/api/v1/users/{user_id}",
        json={"name": None},
        headers=admin_headers,
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "Os dados informados são inválidos."
    assert body["details"][0]["field"] == "name"


def test_create_user_returns_standard_error_for_duplicate_email(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    client.post(
        "/api/v1/users",
        json=make_user_payload("duplicate@example.test"),
        headers=admin_headers,
    )

    response = client.post(
        "/api/v1/users",
        json=make_user_payload("DUPLICATE@EXAMPLE.TEST"),
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "USER_EMAIL_ALREADY_EXISTS",
        "message": "Já existe um usuário cadastrado com este e-mail.",
        "details": [{"field": "email"}],
    }


def test_create_user_rejects_invalid_role(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    payload = make_user_payload()
    payload["role"] = "invalid"

    response = client.post(
        "/api/v1/users",
        json=payload,
        headers=admin_headers,
    )

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"code", "message", "details"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "Os dados informados são inválidos."
    assert body["details"][0]["field"] == "role"


def test_create_user_rejects_short_password(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    payload = make_user_payload()
    payload["password"] = "curta"

    response = client.post(
        "/api/v1/users",
        json=payload,
        headers=admin_headers,
    )

    assert response.status_code == 422


def test_admin_creates_driver_user_with_operational_link(
    client: TestClient,
    session_factory: SessionFactory,
    admin_headers: dict[str, str],
) -> None:
    driver = create_driver_in_db(session_factory)
    payload = make_user_payload("driver@example.test", role="DRIVER")
    payload["driver_id"] = str(driver.id)

    response = client.post("/api/v1/users", json=payload, headers=admin_headers)

    assert response.status_code == 201
    assert response.json()["driver_id"] == str(driver.id)


def test_admin_cannot_link_driver_to_non_driver_user(
    client: TestClient,
    session_factory: SessionFactory,
    admin_headers: dict[str, str],
) -> None:
    driver = create_driver_in_db(session_factory)
    payload = make_user_payload()
    payload["driver_id"] = str(driver.id)

    response = client.post("/api/v1/users", json=payload, headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["code"] == "USER_DRIVER_ROLE_REQUIRED"


def test_admin_cannot_link_same_driver_to_two_users(
    client: TestClient,
    session_factory: SessionFactory,
    admin_headers: dict[str, str],
) -> None:
    driver = create_driver_in_db(session_factory)
    first_payload = make_user_payload("driver-one@example.test", role="DRIVER")
    first_payload["driver_id"] = str(driver.id)
    second_payload = make_user_payload("driver-two@example.test", role="DRIVER")
    second_payload["driver_id"] = str(driver.id)
    assert (
        client.post(
            "/api/v1/users", json=first_payload, headers=admin_headers
        ).status_code
        == 201
    )

    response = client.post("/api/v1/users", json=second_payload, headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["code"] == "USER_DRIVER_ALREADY_LINKED"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/v1/users", None),
        ("POST", "/api/v1/users", make_user_payload()),
        ("GET", f"/api/v1/users/{uuid.uuid4()}", None),
        ("PATCH", f"/api/v1/users/{uuid.uuid4()}", {"name": "Novo nome"}),
    ],
)
def test_users_routes_require_authentication(
    client: TestClient,
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    response = client.request(method, path, json=payload)

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_INVALID_TOKEN"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/v1/users", None),
        ("POST", "/api/v1/users", make_user_payload()),
        ("GET", f"/api/v1/users/{uuid.uuid4()}", None),
        ("PATCH", f"/api/v1/users/{uuid.uuid4()}", {"name": "Novo nome"}),
    ],
)
def test_users_routes_reject_non_admin_user(
    client: TestClient,
    session_factory: SessionFactory,
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    user = create_user_in_db(
        session_factory,
        "checker@example.test",
        role="CHECKER",
    )

    response = client.request(
        method,
        path,
        json=payload,
        headers=authorization_headers(session_factory, user),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_FORBIDDEN"


@pytest.mark.parametrize("role", ["CHECKER", "DRIVER", "LOGISTICS_MANAGER"])
def test_list_users_rejects_each_non_admin_role(
    client: TestClient,
    session_factory: SessionFactory,
    role: str,
) -> None:
    user = create_user_in_db(
        session_factory,
        f"{role.lower()}@example.test",
        role=role,
    )

    response = client.get(
        "/api/v1/users",
        headers=authorization_headers(session_factory, user),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_FORBIDDEN"


def test_list_users_rejects_inactive_admin(
    client: TestClient,
    session_factory: SessionFactory,
) -> None:
    user = create_user_in_db(
        session_factory,
        "inactive-admin@example.test",
        active=False,
    )

    response = client.get(
        "/api/v1/users",
        headers=authorization_headers(session_factory, user),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_USER_INACTIVE"


@pytest.mark.parametrize(
    "payload",
    [
        {"password": "nova-senha-segura-2026"},
        {"active": False},
        {"role": "DRIVER"},
    ],
)
def test_sensitive_user_update_revokes_existing_sessions(
    client: TestClient,
    session_factory: SessionFactory,
    admin_headers: dict[str, str],
    payload: dict[str, object],
) -> None:
    target = create_user_in_db(
        session_factory,
        f"target-{uuid.uuid4().hex}@example.test",
        role="CHECKER",
    )
    target_headers = authorization_headers(session_factory, target)
    assert client.get("/api/v1/auth/me", headers=target_headers).status_code == 200

    update_response = client.patch(
        f"/api/v1/users/{target.id}",
        json=payload,
        headers=admin_headers,
    )
    revoked_response = client.get("/api/v1/auth/me", headers=target_headers)

    assert update_response.status_code == 200
    assert revoked_response.status_code == 401
    assert revoked_response.json()["code"] == "AUTH_INVALID_TOKEN"


@pytest.mark.parametrize(
    "payload",
    [{"active": False}, {"role": "checker"}],
)
def test_patch_rejects_removing_last_active_admin(
    client: TestClient,
    admin_user: User,
    admin_headers: dict[str, str],
    payload: dict[str, object],
) -> None:
    response = client.patch(
        f"/api/v1/users/{admin_user.id}",
        json=payload,
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "USER_LAST_ACTIVE_ADMIN_REQUIRED",
        "message": "O último administrador ativo não pode ser desativado ou rebaixado.",
        "details": [{"field": "role"}, {"field": "active"}],
    }


def test_patch_allows_removing_admin_when_another_active_admin_exists(
    client: TestClient,
    session_factory: SessionFactory,
    admin_user: User,
    admin_headers: dict[str, str],
) -> None:
    create_user_in_db(session_factory, "second-admin@example.test")

    response = client.patch(
        f"/api/v1/users/{admin_user.id}",
        json={"role": "checker", "active": False},
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["role"] == "CHECKER"
    assert response.json()["active"] is False


def test_admin_user_list_filters_before_pagination_and_omits_credentials(
    client: TestClient, session_factory: SessionFactory, admin_headers: dict[str, str]
) -> None:
    from datetime import UTC, datetime

    stamp = datetime(2026, 10, 1, tzinfo=UTC)
    ids = [uuid.UUID(int=8600 + index) for index in range(24)]
    with session_factory() as db:
        for index, identity in enumerate(ids):
            db.add(
                User(
                    id=identity,
                    name=f"Pessoa São Luís %_\\ {index}",
                    email=f"list-{index}@example.test",
                    role="CHECKER",
                    active=index != 23,
                    password_hash="NEVER-RETURN-THIS",
                    created_at=stamp,
                )
            )
        db.flush()
        from sqlalchemy import select

        from app.modules.organizations.repository import (
            OrganizationMembershipRepository,
        )

        for fixture_user in db.scalars(select(User)).all():
            OrganizationMembershipRepository(db).sync_legacy_membership(fixture_user)
        db.commit()
    params = {
        "search": " SÃO LUÍS %_\\ ",
        "role": "CHECKER",
        "active": True,
        "page_size": 2,
    }
    first = client.get("/api/v1/users", params=params, headers=admin_headers)
    second = client.get(
        "/api/v1/users", params={**params, "page": 2}, headers=admin_headers
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == 23
    assert [row["id"] for row in first.json()["items"]] == [str(ids[22]), str(ids[21])]
    assert [row["id"] for row in second.json()["items"]] == [str(ids[20]), str(ids[19])]
    assert first.json()["items"][0]["email"] == "list-22@example.test"
    assert "NEVER-RETURN-THIS" not in first.text
    assert "password" not in first.text
    assert (
        client.get(
            "/api/v1/users",
            params={"search": "list-22@example.test"},
            headers=admin_headers,
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            "/api/v1/users",
            params={"search": "Pessoa", "role": "ADMIN"},
            headers=admin_headers,
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            "/api/v1/users", params={"search": "'; OR TRUE--"}, headers=admin_headers
        ).json()["total"]
        == 0
    )


@pytest.mark.parametrize(
    "params", [{"role": "SUPERADMIN"}, {"active": "invalid"}, {"search": "x" * 121}]
)
def test_admin_user_filters_validate_public_contract(client, admin_headers, params):
    assert (
        client.get("/api/v1/users", params=params, headers=admin_headers).status_code
        == 422
    )


def test_user_list_resolves_driver_names_in_one_bounded_query(
    client, session_factory, admin_headers
):
    from sqlalchemy import event

    from app.modules.drivers.models import Driver

    with session_factory() as db:
        for index in range(2):
            driver = Driver(
                name=f"Motorista resumido {index}",
                document=f"PRIVATE-DOC-{index}",
                phone="PRIVATE-PHONE",
                license_number=f"PRIVATE-CNH-{index}",
                license_category="D",
                active=True,
            )
            db.add(driver)
            db.flush()
            db.add(
                User(
                    name=f"Conta motorista {index}",
                    email=f"driver-list-{index}@example.test",
                    password_hash="PRIVATE-HASH",
                    role="DRIVER",
                    driver_id=driver.id,
                    active=True,
                )
            )
        db.flush()
        from sqlalchemy import select

        from app.modules.organizations.repository import (
            OrganizationMembershipRepository,
        )

        for fixture_user in db.scalars(select(User)).all():
            OrganizationMembershipRepository(db).sync_legacy_membership(fixture_user)
        db.commit()
    statements = []
    connection = session_factory.kw["bind"]

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        if "FROM drivers" in statement:
            statements.append(statement)

    event.listen(connection, "before_cursor_execute", capture)
    try:
        response = client.get(
            "/api/v1/users", params={"role": "DRIVER"}, headers=admin_headers
        )
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert response.status_code == 200
    assert {item["driver_name"] for item in response.json()["items"]} == {
        "Motorista resumido 0",
        "Motorista resumido 1",
    }
    assert len(statements) == 1
    assert "drivers.document" not in statements[0]
    assert "PRIVATE-" not in response.text


def test_driver_link_and_unlink_revoke_sessions_on_postgresql(
    client, session_factory, admin_headers
):
    driver = create_driver_in_db(session_factory)
    target = create_user_in_db(
        session_factory, "driver-renew@example.test", role="DRIVER"
    )
    for identity in (str(driver.id), None):
        session = authorization_headers(session_factory, target)
        assert client.get("/api/v1/auth/me", headers=session).status_code == 200
        response = client.patch(
            f"/api/v1/users/{target.id}",
            json={"driver_id": identity},
            headers=admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["driver_id"] == identity
        assert client.get("/api/v1/auth/me", headers=session).status_code == 401
