import uuid
from unittest.mock import Mock

import pytest

from app.database.readiness import ReadinessCheckError, ReadinessFailureReason
from app.main import app
from app.modules.integration_health.schemas import IntegrationSignal
from tests.integration.auth_helpers import issue_session_headers
from tests.integration.test_platform_administration import owner
from tests.integration.test_users_api import create_user_in_db

__all__ = ("owner",)


@pytest.fixture
def headers(owner):
    return owner[1]


@pytest.fixture
def checker(monkeypatch):
    value = Mock(timeout_seconds=0.1)
    monkeypatch.setattr(app.state, "readiness_checker", value)
    return value


def test_owner_reads_current_statuses_and_correlation(
    client, headers, checker, session_factory
):
    response = client.get("/api/v1/platform/health", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["overall_status"] == "PARTIAL"
    assert uuid.UUID(body["correlation_id"])
    assert body["correlation_id"] == response.headers["X-Request-ID"]
    assert len(body["components"]) == 6
    assert set(body) == {"checked_at", "correlation_id", "overall_status", "components"}
    assert all(
        set(item) == {"component", "mode", "status", "configured", "reason_code"}
        for item in body["components"]
    )
    assert response.headers["cache-control"] == "no-store"
    checker.check.assert_called_once()
    from sqlalchemy import select

    from app.modules.platform.models import PlatformAuditEvent

    with session_factory() as db:
        assert (
            db.scalar(
                select(PlatformAuditEvent.id).where(
                    PlatformAuditEvent.action == "PLATFORM_HEALTH_VIEWED",
                    PlatformAuditEvent.target_id == uuid.UUID(body["correlation_id"]),
                )
            )
            is not None
        )


@pytest.mark.parametrize("role", ["ADMIN", "LOGISTICS_MANAGER", "CHECKER", "DRIVER"])
def test_roles_cannot_access_or_execute_diagnostics(
    client, session_factory, checker, role
):
    user = create_user_in_db(session_factory, "role@example.test", role)
    response = client.get(
        "/api/v1/platform/health",
        headers=issue_session_headers(session_factory, user.id),
    )
    assert response.status_code == 401
    checker.check.assert_not_called()


def test_anonymous_cannot_execute_diagnostics(client, checker):
    assert client.get("/api/v1/platform/health").status_code == 401
    checker.check.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        ReadinessCheckError(ReadinessFailureReason.TIMEOUT),
        RuntimeError("postgresql://user:password@privatehost stack trace"),
    ],
)
def test_failure_is_partial_safe_and_http200(client, headers, checker, error):
    checker.check.side_effect = error
    response = client.get("/api/v1/platform/health", headers=headers)
    assert response.status_code == 200
    assert response.json()["overall_status"] == "DEGRADED"
    assert "password" not in response.text
    assert "privatehost" not in response.text
    assert "stack trace" not in response.text


class ApprovedSource:
    async def read_signal(self, *, timeout_seconds):
        return IntegrationSignal(
            mode="REAL", configured=True, approved=True, status="AVAILABLE"
        )


def test_real_provider_signal_requires_explicit_server_registration(
    client, headers, checker, monkeypatch
):
    monkeypatch.setattr(
        app.state, "integration_health_sources", {"ai": ApprovedSource()}
    )
    response = client.get("/api/v1/platform/health", headers=headers)
    ai = next(
        item for item in response.json()["components"] if item["component"] == "ai"
    )
    assert ai["mode"] == "REAL"
    assert ai["status"] == "AVAILABLE"
    assert "token" not in response.text


@pytest.mark.parametrize("configured", [True, False])
def test_existing_webhook_runtime_is_reported_without_configuration_leak(
    client, headers, checker, monkeypatch, configured
):
    runtime = object() if configured else None
    monkeypatch.setattr(app.state, "inbound_webhook", runtime)
    response = client.get("/api/v1/platform/health", headers=headers)
    assert response.status_code == 200
    body = response.json()
    webhook = next(c for c in body["components"] if c["component"] == "webhook")
    assert webhook["configured"] is configured
    assert webhook["status"] == ("AVAILABLE" if configured else "NOT_CONFIGURED")
    assert webhook["reason_code"] == (
        "RUNTIME_CONFIGURED" if configured else "NOT_CONFIGURED"
    )
    notifications = next(
        c for c in body["components"] if c["component"] == "notifications"
    )
    assert notifications["status"] == "LIMITED"
    assert notifications["reason_code"] == "WORKER_NOT_OBSERVED"
    assert "OC83_PENDING" not in response.text
    assert "OC84_PENDING" not in response.text
    assert set(webhook) == {"component", "mode", "status", "configured", "reason_code"}
