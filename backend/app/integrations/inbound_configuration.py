"""Trusted operator bindings, never accepted from webhook request bodies."""

import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, SecretBytes, field_validator

from app.modules.external_commands.schemas import CommandName


class InboundIntegrationConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    integration_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")
    organization_id: uuid.UUID
    signing_key: SecretBytes = Field(repr=False)
    bindings: dict[str, uuid.UUID] = Field(min_length=1, max_length=1000)
    capabilities: frozenset[CommandName] = Field(min_length=1)

    @field_validator("signing_key")
    @classmethod
    def strong_key(cls, value: SecretBytes) -> SecretBytes:
        if len(value.get_secret_value()) < 32:
            raise ValueError("Integration signing keys require at least 32 bytes.")
        return value

    @field_validator("bindings")
    @classmethod
    def bounded_subjects(cls, value: dict[str, uuid.UUID]) -> dict[str, uuid.UUID]:
        if any(
            re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", subject) is None
            for subject in value
        ):
            raise ValueError("Invalid configured integration subject.")
        return value
