"""Mocked upstream and gateway fixtures."""

from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app

UPSTREAM_TEST_URL = "http://upstream.test"
GATEWAY_TEST_URL = "http://gateway.test"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def upstream_router() -> respx.Router:
    return respx.Router(base_url=UPSTREAM_TEST_URL)


@pytest.fixture
def gateway_app(upstream_router: respx.Router) -> FastAPI:
    settings = Settings(upstream_url=UPSTREAM_TEST_URL)
    mocked_transport = httpx.MockTransport(upstream_router.async_handler)
    return create_app(settings=settings, transport=mocked_transport)


@pytest.fixture
async def gateway_client(gateway_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with gateway_app.router.lifespan_context(gateway_app):
        gateway_transport = httpx.ASGITransport(app=gateway_app)
        async with httpx.AsyncClient(
            transport=gateway_transport, base_url=GATEWAY_TEST_URL
        ) as test_client:
            yield test_client
