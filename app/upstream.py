"""Shared upstream client and error mapping."""

import httpx
from fastapi import Request

from app.config import Settings

CONNECT_RETRIES = 2


def create_upstream_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """Create the client with timeouts and connect retries."""
    timeout = httpx.Timeout(
        connect=settings.connect_timeout,
        read=settings.read_timeout,
        write=settings.write_timeout,
        pool=settings.pool_timeout,
    )
    # httpx retries only failed connects, so this is safe for POST too.
    upstream_transport = transport or httpx.AsyncHTTPTransport(retries=CONNECT_RETRIES)
    return httpx.AsyncClient(
        base_url=settings.upstream_base_url, timeout=timeout, transport=upstream_transport
    )


def get_upstream_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.client
