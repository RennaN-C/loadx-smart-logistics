"""Independent server-side signing keys bind A/B without accepting tenant claims."""

import hashlib
import hmac
import json
import uuid

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.integrations.inbound_webhook import build_inbound_webhook
from app.modules.external_commands.errors import ExternalCommandError


def configurations():
    return [
        {
            "integration_id": f"company-{label}",
            "organization_id": str(uuid.uuid4()),
            "signing_key": label * 32,
            "bindings": {"operator": str(uuid.uuid4())},
            "capabilities": ["START_TRIP"],
        }
        for label in ("A", "B")
    ]


def settings_for(configs):
    return Settings(
        _env_file=None,
        app_env="local",
        database_url="postgresql+psycopg://localhost/unit_test",
        secret_key="unit-secret-independent-from-inbound-keys",
        inbound_webhook_enabled=True,
        inbound_webhook_integrations=json.dumps(configs),
    )


def test_registry_resolves_organization_and_actor_from_distinct_verified_keys():
    configs = configurations()
    runtime = build_inbound_webhook(settings_for(configs))
    try:
        body = b'{"test":"same bytes for either company"}'
        for configured in configs:
            signature = hmac.new(
                configured["signing_key"].encode(), body, hashlib.sha256
            ).hexdigest()
            integration = runtime.commands.authenticator.authenticate(body, signature)
            assert integration.organization_id == uuid.UUID(
                configured["organization_id"]
            )
            assert runtime.commands.actor_resolver.resolve(
                integration, "operator"
            ) == uuid.UUID(configured["bindings"]["operator"])
            with pytest.raises(ExternalCommandError):
                runtime.commands.authenticator.authenticate(
                    body + b"tampered", signature
                )
        with pytest.raises(ExternalCommandError):
            runtime.commands.authenticator.authenticate(body, "0" * 64)
    finally:
        runtime.engine.dispose()


@pytest.mark.parametrize("duplicate", ["signing_key", "integration_id"])
def test_ambiguous_registry_is_rejected_at_startup(duplicate):
    configs = configurations()
    configs[1][duplicate] = configs[0][duplicate]
    with pytest.raises(ValidationError):
        settings_for(configs)
