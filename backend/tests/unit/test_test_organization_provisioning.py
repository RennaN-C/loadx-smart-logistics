"""Operator provisioning fails closed before reading a password or opening a DB."""

import sys
import uuid

import pytest

from scripts import provision_test_organizations as command


@pytest.mark.parametrize("opt_in", [False, True])
def test_cli_requires_test_opt_in_and_exact_target_before_password_prompt(
    monkeypatch, opt_in
):
    arguments = [
        "provision",
        "--run-id",
        str(uuid.uuid4()),
        "--expected-host",
        "wrong-target.invalid",
        "--expected-database",
        "wrong-test-database",
        "--organization-a",
        "Fictícia A",
        "--organization-b",
        "Fictícia B",
        "--email-a",
        "operator@example.test",
        "--email-b",
        "operator@example.test",
    ]
    monkeypatch.setattr(sys, "argv", arguments)
    if opt_in:
        monkeypatch.setenv("LOADX_TEST_PROVISIONING", "1")
    else:
        monkeypatch.delenv("LOADX_TEST_PROVISIONING", raising=False)
    monkeypatch.setattr(
        command,
        "getpass",
        lambda *_: pytest.fail("Password must not be requested for an invalid target"),
    )
    monkeypatch.setattr(
        command,
        "provision",
        lambda *_args, **_kwargs: pytest.fail(
            "Invalid target must not open a transaction"
        ),
    )
    with pytest.raises(SystemExit) as rejected:
        command.main()
    assert rejected.value.code == 2


def test_cli_validation_errors_never_print_passwords(monkeypatch, capsys):
    from app.core.config import settings
    from app.modules.users.schemas import UserCreate

    monkeypatch.setattr(
        settings, "database_url", "postgresql+psycopg://unit.invalid/fixture"
    )
    monkeypatch.setenv("LOADX_TEST_PROVISIONING", "1")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "provision",
            "--run-id",
            str(uuid.uuid4()),
            "--expected-host",
            "unit.invalid",
            "--expected-database",
            "fixture",
            "--organization-a",
            "Fictícia A",
            "--organization-b",
            "Fictícia B",
            "--email-a",
            "operator@example.test",
            "--email-b",
            "operator@example.test",
        ],
    )
    hidden_password = "shh"
    monkeypatch.setattr(command, "getpass", lambda *_: hidden_password)

    def invalid(*_args, **_kwargs):
        UserCreate(
            name="Fictício",
            email="operator@example.test",
            password=hidden_password,
            role="ADMIN",
            active=True,
        )

    monkeypatch.setattr(command, "provision", invalid)
    with pytest.raises(SystemExit) as rejected:
        command.main()
    assert rejected.value.code == 2
    output = capsys.readouterr()
    assert hidden_password not in output.out + output.err
    assert "password" in output.err
