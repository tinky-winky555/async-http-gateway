"""Gateway endpoints."""

import json
import re
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse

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
