"""Gateway endpoints."""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request

from app.models import PatchedGet
from app.upstream import (
    build_unexpected_shape_error,
    get_upstream_client,
    parse_upstream_json,
    send_upstream_request,
)

router = APIRouter()

UpstreamClient = Annotated[httpx.AsyncClient, Depends(get_upstream_client)]


@router.get("/get", response_model=PatchedGet)
async def get_patched_upstream_json(request: Request, client: UpstreamClient) -> PatchedGet:
    """Proxy /get with query params and add patched."""
    # Keep repeated keys (foo=1&foo=2).
    query_params = request.query_params.multi_items()
    upstream_request = client.build_request("GET", "/get", params=query_params)
    upstream_response = await send_upstream_request(client, upstream_request)
    upstream_json = parse_upstream_json(upstream_response)
    if not isinstance(upstream_json, dict):
        raise build_unexpected_shape_error(upstream_response)
    return PatchedGet.model_validate(upstream_json | {"patched": True})
