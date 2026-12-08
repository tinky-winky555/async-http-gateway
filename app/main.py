"""Application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import Settings
from app.log import RequestIdMiddleware, log_event
from app.models import ErrorResponse
from app.routes import router
from app.upstream import UpstreamError, create_upstream_client


async def respond_with_upstream_error(_request: Request, error: UpstreamError) -> JSONResponse:
    """Log the failure and return its JSON body."""
    log_event(error.log_event_name, level=logging.WARNING, **error.log_fields)
    error_body = ErrorResponse(detail=error.detail)
    return JSONResponse(error_body.model_dump(), status_code=error.status_code)


def create_app(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    """Build the gateway with one shared upstream client."""
    gateway_settings = settings or Settings()

    @asynccontextmanager
    async def open_shared_client(app: FastAPI) -> AsyncIterator[None]:
        async with create_upstream_client(gateway_settings, transport) as upstream_client:
            app.state.client = upstream_client
            yield

    app = FastAPI(title="async-http-gateway", lifespan=open_shared_client)
    app.add_exception_handler(UpstreamError, respond_with_upstream_error)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(router)
    return app


app = create_app()
