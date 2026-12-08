"""Gateway endpoints against a mocked upstream."""

import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.config import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    DEFAULT_WRITE_TIMEOUT_SECONDS,
    Settings,
)

pytestmark = pytest.mark.anyio

SETTINGS_ENV_NAMES = (
    "UPSTREAM_URL",
    "CONNECT_TIMEOUT",
    "READ_TIMEOUT",
    "WRITE_TIMEOUT",
    "POOL_TIMEOUT",
)


def test_settings_defaults_work_without_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_name in SETTINGS_ENV_NAMES:
        monkeypatch.delenv(env_name, raising=False)

    settings = Settings()

    assert settings.upstream_base_url == "http://httpbin:8080"
    assert settings.connect_timeout == DEFAULT_CONNECT_TIMEOUT_SECONDS
    assert settings.read_timeout == DEFAULT_READ_TIMEOUT_SECONDS
    assert settings.write_timeout == DEFAULT_WRITE_TIMEOUT_SECONDS
    assert settings.pool_timeout == DEFAULT_POOL_TIMEOUT_SECONDS


def test_invalid_timeout_is_rejected_at_startup() -> None:
    with pytest.raises(ValidationError):
        Settings(connect_timeout=0)


async def test_shared_client_is_closed_after_shutdown(gateway_app: FastAPI) -> None:
    async with gateway_app.router.lifespan_context(gateway_app):
        shared_client = gateway_app.state.client
        assert not shared_client.is_closed

    assert shared_client.is_closed
