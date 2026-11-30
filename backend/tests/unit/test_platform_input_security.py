import pytest
from pydantic import ValidationError

from app.modules.platform.schemas import (
    InvitationAccept,
    PlatformLogin,
    Reason,
    RegistrationWrite,
)


def test_existing_password_and_factor_are_not_silently_normalized():
    value = PlatformLogin(
        email=" user@example.test ", password="  Frase privada!2026  ", code=" 123456 "
    )
    assert value.email == "user@example.test"
    assert value.password.get_secret_value() == "  Frase privada!2026  "
    assert value.code.get_secret_value() == " 123456 "
    assert value.model_dump()["password"] != "  Frase privada!2026  "


def test_invitation_bearer_and_existing_password_preserve_exact_input():
    value = InvitationAccept(
        token=" " + "a" * 43 + " ",
        name=" Pessoa fictícia ",
        password="  Frase privada!2026  ",
        second_factor=" recovery-code ",
    )
    assert value.name == "Pessoa fictícia"
    assert value.token.get_secret_value() == " " + "a" * 43 + " "
    assert value.password.get_secret_value() == "  Frase privada!2026  "
    assert value.second_factor.get_secret_value() == " recovery-code "


def test_whitespace_is_not_an_administrative_reason_or_legal_name():
    with pytest.raises(ValidationError):
        Reason(reason=" " * 10)
    with pytest.raises(ValidationError):
        RegistrationWrite(
            legal_name="  ", display_name="Fictícia", email="ficticia@example.test"
        )
