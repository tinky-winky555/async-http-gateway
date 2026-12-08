"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.config import Settings
from app.routes import router
from app.upstream import create_upstream_client


def create_app(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    """Build the gateway with one shared upstream client."""
    gateway_settings = settings or Settings()

    @asynccontextmanager
    async def open_shared_client(app: FastAPI) -> AsyncIterator[None]:
        async with create_upstream_client(gateway_settings, transport) as client:
            app.state.client = client
            yield

    app = FastAPI(title="async-http-gateway", lifespan=open_shared_client)
    app.include_router(router)
    return app


app = create_app()
