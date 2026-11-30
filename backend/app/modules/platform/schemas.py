import uuid
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
)

from app.modules.company_profile.schemas import CompanyProfileInput
from app.modules.users.schemas import EMAIL_PATTERN


class Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=False, hide_input_in_errors=True
    )

    @field_validator("*", mode="before")
    @classmethod
    def normalize_nonsecret_text(cls, value: object, info: ValidationInfo) -> object:
        # Existing passwords and bearer tokens must retain their exact bytes.
        if isinstance(value, str) and info.field_name not in {
            "password",
            "code",
            "token",
            "second_factor",
        }:
            return value.strip()
        return value


class PlatformLogin(Input):
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    password: SecretStr = Field(min_length=1, max_length=128)
    code: SecretStr = Field(min_length=6, max_length=128)


class Reason(Input):
    reason: str = Field(min_length=8, max_length=255)


class OrganizationWrite(CompanyProfileInput):
    pass


class OrganizationState(Reason):
    status: Literal["ACTIVE", "SUSPENDED", "CANCELED"]
    test_days: int = Field(default=7, ge=1, le=30)


class InvitationWrite(Reason):
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)
    role: Literal["ADMIN", "LOGISTICS_MANAGER", "CHECKER"] = "ADMIN"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class InvitationAccept(Input):
    token: SecretStr = Field(min_length=32, max_length=128)
    name: str = Field(min_length=2, max_length=120)
    password: SecretStr = Field(min_length=12, max_length=128)
    second_factor: SecretStr | None = None


class MembershipWrite(Reason):
    status: Literal["ACTIVE", "SUSPENDED", "REMOVED"]
    role: Literal["ADMIN", "LOGISTICS_MANAGER", "CHECKER", "DRIVER", "CUSTOM"]


class RegistrationWrite(Input):
    legal_name: str = Field(min_length=2, max_length=160)
    display_name: str = Field(min_length=2, max_length=160)
    email: str = Field(max_length=255, pattern=EMAIL_PATTERN)


class TokenInput(Input):
    token: SecretStr = Field(min_length=32, max_length=128)


class SupportWrite(Reason):
    organization_id: uuid.UUID
    event_id: uuid.UUID
    minutes: int = Field(default=30, ge=1, le=60)


class SupportDecision(Input):
    approve: bool


class PlatformSettingsWrite(Reason):
    registration_open: bool
    support_contact: str = Field(max_length=255, pattern=EMAIL_PATTERN)
