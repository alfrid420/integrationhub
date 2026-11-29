"""Shared serializer helpers: model -> schema dict (secrets masked)."""
from . import secrets as secrets_mod
from .models import Connector


def connector_out(c: Connector) -> dict:
    secret_plain = ""
    if c.secret_encrypted:
        try:
            secret_plain = secrets_mod.decrypt_secret(c.secret_encrypted)
        except ValueError:
            secret_plain = ""
    return {
        "id": c.id,
        "name": c.name,
        "kind": c.kind,
        "system_type": c.system_type,
        "endpoint_url": c.endpoint_url,
        "webhook_key": c.webhook_key,
        "secret_masked": secrets_mod.mask_secret(secret_plain) if secret_plain else "—",
        "mode": c.mode,
        "simulate_down": c.simulate_down,
        "mock_fail_code": c.mock_fail_code,
        "mapping": c.mapping_json or [],
        "routes": c.routes_json or [],
        "retry_max_attempts": c.retry_max_attempts,
        "retry_base_seconds": c.retry_base_seconds,
        "enabled": c.enabled,
        "created_at": c.created_at,
    }
