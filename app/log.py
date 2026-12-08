"""Gateway logger, request-id context and access log."""

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOGGER_NAME = "gateway"
REQUEST_ID_HEADER = "X-Request-ID"
MAX_REQUEST_ID_LENGTH = 128
NO_REQUEST_ID = "-"
MILLISECONDS_PER_SECOND = 1000
DURATION_DECIMALS = 1

request_id_var: ContextVar[str] = ContextVar("request_id", default=NO_REQUEST_ID)


class JsonFormatter(logging.Formatter):
    """One JSON object per log record."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": getattr(record, "event", record.getMessage()),
            "request_id": request_id_var.get(),
        }
        log_entry.update(getattr(record, "fields", {}))
        return json.dumps(log_entry, default=str)


def create_gateway_logger() -> logging.Logger:
    """Logger writing JSON lines to stdout."""
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(JsonFormatter())
    gateway_logger = logging.getLogger(LOGGER_NAME)
    gateway_logger.addHandler(stdout_handler)
    gateway_logger.setLevel(logging.INFO)
    # Root handlers (uvicorn, pytest) would print every record a second time.
    gateway_logger.propagate = False
    return gateway_logger


logger = create_gateway_logger()


def log_event(event_name: str, *, level: int = logging.INFO, **fields: object) -> None:
    """Log a named event with extra fields."""
    logger.log(level, event_name, extra={"event": event_name, "fields": fields})


def is_valid_request_id(client_request_id: str) -> bool:
    return (
        bool(client_request_id)
        and len(client_request_id) <= MAX_REQUEST_ID_LENGTH
        and client_request_id.isascii()
        and client_request_id.isprintable()
    )


def choose_request_id(client_request_id: str | None) -> str:
    """Client's id if valid, else a new one."""
    if client_request_id is not None and is_valid_request_id(client_request_id):
        return client_request_id
    return uuid.uuid4().hex


def measure_duration_ms(started_at: float) -> float:
    elapsed_seconds = time.perf_counter() - started_at
    return round(elapsed_seconds * MILLISECONDS_PER_SECOND, DURATION_DECIMALS)


class RequestIdMiddleware:
    """Pure ASGI: request-id per request and one access record."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = choose_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        request_id_token = request_id_var.set(request_id)
        response_status: int | None = None
        started_at = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = message["status"]
                MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            log_event(
                "request",
                method=scope["method"],
                path=scope["path"],
                status=response_status,
                duration_ms=measure_duration_ms(started_at),
            )
            # In-process tests run the app in the caller's task; reset stops the id leaking.
            request_id_var.reset(request_id_token)
