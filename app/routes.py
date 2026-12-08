"""Gateway endpoints."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, StreamingResponse

from app.log import log_event
from app.models import PatchedGet, PostEcho
from app.upstream import (
    build_unexpected_shape_error,
    get_upstream_client,
    parse_upstream_json,
    send_upstream_request,
)

router = APIRouter()

UpstreamClient = Annotated[httpx.AsyncClient, Depends(get_upstream_client)]

WORD_SO_PATTERN = re.compile(r"\bso\b", re.IGNORECASE)

MIN_STREAM_BYTES = 1
MAX_STREAM_BYTES = 1_048_576

StreamByteCount = Annotated[int, Path(ge=MIN_STREAM_BYTES, le=MAX_STREAM_BYTES)]

JSON_BODY_OPENAPI = {
    "requestBody": {"required": True, "content": {"application/json": {"schema": {}}}}
}


@router.get("/get", response_model=PatchedGet)
async def get_patched_upstream_json(
    request: Request, upstream_client: UpstreamClient
) -> PatchedGet:
    """Proxy /get with query params and add patched."""
    # Keep repeated keys (foo=1&foo=2).
    query_params = request.query_params.multi_items()
    upstream_request = upstream_client.build_request("GET", "/get", params=query_params)
    upstream_response = await send_upstream_request(upstream_client, upstream_request)
    upstream_json = parse_upstream_json(upstream_response)
    if not isinstance(upstream_json, dict):
        raise build_unexpected_shape_error(upstream_response)
    return PatchedGet.model_validate(upstream_json | {"patched": True})


async def read_json_body(request: Request) -> object:
    """Parse the raw body as JSON, else 422."""
    # Ignore Content-Type: curl -d sends form-urlencoded.
    raw_body = await request.body()
    try:
        return json.loads(raw_body)
    except ValueError as error:
        raise RequestValidationError(
            [{"type": "json_invalid", "loc": ("body",), "msg": "Request body is not valid JSON"}]
        ) from error


def has_echo_fields(upstream_json: object) -> bool:
    if not isinstance(upstream_json, dict):
        return False
    return "json" in upstream_json and isinstance(upstream_json.get("origin"), str)


@router.post("/post", response_model=PostEcho, openapi_extra=JSON_BODY_OPENAPI)
async def echo_posted_json(
    request_json: Annotated[object, Depends(read_json_body)], upstream_client: UpstreamClient
) -> PostEcho:
    """Post the JSON upstream and echo it back."""
    upstream_request = upstream_client.build_request("POST", "/post", json=request_json)
    upstream_response = await send_upstream_request(upstream_client, upstream_request)
    upstream_json = parse_upstream_json(upstream_response)
    if not has_echo_fields(upstream_json):
        raise build_unexpected_shape_error(upstream_response)
    # httpbin echoes JSON bodies under "json", not "form".
    return PostEcho(form=upstream_json["json"], origin=upstream_json["origin"])


def wrap_word_so(match: re.Match[str]) -> str:
    return f"#{match.group(0)}#"


@router.get("/html", response_class=HTMLResponse)
async def get_html_with_marked_so(upstream_client: UpstreamClient) -> HTMLResponse:
    """Fetch upstream /html and wrap each word so."""
    upstream_request = upstream_client.build_request("GET", "/html")
    upstream_response = await send_upstream_request(upstream_client, upstream_request)
    marked_html = WORD_SO_PATTERN.sub(wrap_word_so, upstream_response.text)
    return HTMLResponse(marked_html)


async def relay_chunks(upstream_response: httpx.Response) -> AsyncIterator[bytes]:
    """Yield upstream chunks; always close upstream."""
    try:
        async for chunk in upstream_response.aiter_bytes():
            yield chunk
    except asyncio.CancelledError:
        log_event("client_disconnected", url=str(upstream_response.url))
        raise
    except httpx.HTTPError as error:
        # Re-raise so the client sees an aborted stream, not a truncated one.
        log_event(
            "upstream_stream_error",
            level=logging.WARNING,
            url=str(upstream_response.url),
            error_type=type(error).__name__,
        )
        raise
    finally:
        await upstream_response.aclose()


@router.get("/stream/{n}", response_class=StreamingResponse)
async def stream_upstream_bytes(
    n: StreamByteCount, upstream_client: UpstreamClient
) -> StreamingResponse:
    """Relay upstream /stream-bytes unbuffered; n is the number of bytes to stream."""
    upstream_request = upstream_client.build_request("GET", f"/stream-bytes/{n}")
    # Open upstream first: once streaming starts, 200 is already sent.
    upstream_response = await send_upstream_request(upstream_client, upstream_request, stream=True)
    return StreamingResponse(relay_chunks(upstream_response), media_type="application/octet-stream")
