import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.modules.organizations.platform_owner_bootstrap import run_bootstrap
from app.modules.organizations.platform_owner_service import (
    PlatformOwnerBootstrapError,
    PlatformOwnerBootstrapService,
)


def _arguments():
    return [
        "--user-id",
        str(uuid.uuid4()),
        "--reason",
        "Provisionamento fictício",
        "--operator-reference",
        "operator-local-01",
        "--approval-reference",
        "CHANGE-TEST-01",
    ]


@pytest.mark.parametrize("arguments", [[], ["--help"], ["--user-id", "invalid"]])
def test_cli_does_not_open_database_when_parser_exits(arguments):
    factory = MagicMock()
    with pytest.raises(SystemExit):
        run_bootstrap(arguments, session_factory=factory)
    factory.assert_not_called()


@pytest.mark.parametrize(
    "replacement",
    [
        {"reason": "   "},
        {"reason": "x" * 256},
        {"operator_reference": "operator@example.test"},
        {"operator_reference": None},
        {"approval_reference": "CHANGE\nTEST"},
        {"approval_reference": ""},
    ],
)
def test_invalid_provisioning_input_never_acquires_lock_or_prints_reason(
    replacement, caplog
):
    db = MagicMock()
    service = PlatformOwnerBootstrapService(db)
    service.repository = MagicMock()
    values = {
        "user_id": uuid.uuid4(),
        "reason": "Provisionamento fictício",
        "operator_reference": "operator-local-01",
        "approval_reference": "CHANGE-TEST-01",
        **replacement,
    }
    with pytest.raises(PlatformOwnerBootstrapError, match="INVALID_INPUT"):
        service.bootstrap(**values)
    service.repository.try_lock_bootstrap.assert_not_called()
    db.commit.assert_not_called()
    assert "Provisionamento fictício" not in caplog.text


@pytest.mark.parametrize("grant_ids", [[1], [2], [1, 2]])
def test_existing_or_ambiguous_grant_state_never_reprovisions(grant_ids):
    db = MagicMock()
    service = PlatformOwnerBootstrapService(db)
    service.repository = MagicMock()
    service.identity = MagicMock()
    service.repository.try_lock_bootstrap.return_value = True
    service.repository.list_grants_for_update.return_value = [
        SimpleNamespace(id=i) for i in grant_ids
    ]
    expected = "GRANT_ALREADY_EXISTS" if grant_ids == [1] else "AMBIGUOUS_GRANT_STATE"
    with pytest.raises(PlatformOwnerBootstrapError, match=expected):
        service.bootstrap(
            uuid.uuid4(),
            "Fictício",
            operator_reference="operator-01",
            approval_reference="CHANGE-01",
        )
    service.identity.lock_account_security_state.assert_not_called()
    service.repository.add_initial_grant.assert_not_called()
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


def test_cli_forwards_exact_target_and_audit_references_without_printing_reason(
    monkeypatch,
):
    import app.modules.organizations.platform_owner_bootstrap as command

    factory = MagicMock()
    provisioner = MagicMock()
    monkeypatch.setattr(command, "PlatformOwnerBootstrapService", provisioner)
    output = []
    arguments = _arguments()
    assert run_bootstrap(arguments, session_factory=factory, write=output.append) == 0
    provisioner.return_value.bootstrap.assert_called_once_with(
        uuid.UUID(arguments[1]),
        arguments[3],
        operator_reference=arguments[5],
        approval_reference=arguments[7],
    )
    assert arguments[3] not in " ".join(output)


def test_cli_refusal_has_failure_exit_code(monkeypatch):
    import app.modules.organizations.platform_owner_bootstrap as command

    factory = MagicMock()
    provisioner = MagicMock()
    provisioner.return_value.bootstrap.side_effect = PlatformOwnerBootstrapError(
        "GRANT_ALREADY_EXISTS"
    )
    monkeypatch.setattr(command, "PlatformOwnerBootstrapService", provisioner)
    output = []
    assert (
        run_bootstrap(_arguments(), session_factory=factory, write=output.append) == 1
    )
    assert "GRANT_ALREADY_EXISTS" in output[0]
