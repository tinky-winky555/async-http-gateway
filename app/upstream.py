"""Shared upstream client and error mapping."""

import httpx
from fastapi import Request, status

from app.config import Settings
from app.log import REQUEST_ID_HEADER, request_id_var

CONNECT_RETRIES = 2


class UpstreamError(Exception):
    """Upstream failure answered with 502 or 504."""

    def __init__(
        self, status_code: int, detail: str, log_event_name: str, **log_fields: object
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.log_event_name = log_event_name
        self.log_fields = log_fields


async def add_request_id_header(upstream_request: httpx.Request) -> None:
    upstream_request.headers[REQUEST_ID_HEADER] = request_id_var.get()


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
        base_url=settings.upstream_base_url,
        timeout=timeout,
        transport=upstream_transport,
        event_hooks={"request": [add_request_id_header]},
    )


def get_upstream_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.client


async def send_upstream_request(
    upstream_client: httpx.AsyncClient, upstream_request: httpx.Request, *, stream: bool = False
) -> httpx.Response:
    """Send upstream; map failures to UpstreamError."""
    upstream_url = str(upstream_request.url)
    # TimeoutException is a RequestError, so it must come first.
    try:
        upstream_response = await upstream_client.send(upstream_request, stream=stream)
    except httpx.TimeoutException as error:
        raise UpstreamError(
            status.HTTP_504_GATEWAY_TIMEOUT,
            "upstream timeout",
            "upstream_timeout",
            url=upstream_url,
        ) from error
    except httpx.RequestError as error:
        raise UpstreamError(
            status.HTTP_502_BAD_GATEWAY,
            "upstream unavailable",
            "upstream_unavailable",
            url=upstream_url,
            error_type=type(error).__name__,
        ) from error
    if upstream_response.is_error:
        # Release the connection; matters for streamed responses.
        await upstream_response.aclose()
        raise UpstreamError(
            status.HTTP_502_BAD_GATEWAY,
            "upstream error",
            "upstream_error_status",
            url=upstream_url,
            upstream_status=upstream_response.status_code,
        )
    return upstream_response


def parse_upstream_json(upstream_response: httpx.Response) -> object:
    """Decode upstream JSON or raise UpstreamError."""
    try:
        return upstream_response.json()
    except ValueError as error:
        raise UpstreamError(
            status.HTTP_502_BAD_GATEWAY,
            "upstream returned invalid JSON",
            "upstream_invalid_json",
            url=str(upstream_response.url),
        ) from error


def build_unexpected_shape_error(upstream_response: httpx.Response) -> UpstreamError:
    """Error for upstream JSON of the wrong shape."""
    return UpstreamError(
        status.HTTP_502_BAD_GATEWAY,
        "upstream returned unexpected JSON shape",
        "upstream_unexpected_json",
        url=str(upstream_response.url),
    )
