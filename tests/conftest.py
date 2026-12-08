"""Mocked upstream and gateway fixtures."""

import asyncio
import json
import logging
import socket
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
import respx
import uvicorn
from fastapi import FastAPI

from app.config import Settings
from app.log import LOGGER_NAME, JsonFormatter
from app.main import create_app

UPSTREAM_TEST_URL = "http://upstream.test"
GATEWAY_TEST_URL = "http://gateway.test"
LOCALHOST = "127.0.0.1"
ANY_FREE_PORT = 0
SERVER_SHUTDOWN_TIMEOUT_SECONDS = 2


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


@pytest.fixture
async def live_gateway_url(gateway_app: FastAPI) -> AsyncIterator[str]:
    """Serve the gateway on a real socket; in-process transports buffer bodies."""
    # The socket listens before uvicorn starts, so early requests wait in its backlog.
    listening_socket = socket.create_server((LOCALHOST, ANY_FREE_PORT))
    _host, bound_port = listening_socket.getsockname()
    server_config = uvicorn.Config(
        gateway_app,
        log_level="warning",
        timeout_graceful_shutdown=SERVER_SHUTDOWN_TIMEOUT_SECONDS,
    )
    server = uvicorn.Server(server_config)
    serve_task = asyncio.create_task(server.serve(sockets=[listening_socket]))
    yield f"http://{LOCALHOST}:{bound_port}"
    server.should_exit = True
    await serve_task


class JsonEntryCollector(logging.Handler):
    """Keeps gateway records as the dicts the JSON formatter writes."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.entries: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.entries.append(json.loads(self.format(record)))


@pytest.fixture
def gateway_log_entries() -> Iterator[list[dict[str, Any]]]:
    collector = JsonEntryCollector()
    gateway_logger = logging.getLogger(LOGGER_NAME)
    gateway_logger.addHandler(collector)
    yield collector.entries
    gateway_logger.removeHandler(collector)
