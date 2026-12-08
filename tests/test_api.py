"""Gateway endpoints against a mocked upstream."""

import json
import logging

import httpx
import pytest
import respx
from fastapi import FastAPI, status
from pydantic import ValidationError

from app.config import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    DEFAULT_WRITE_TIMEOUT_SECONDS,
    Settings,
)

pytestmark = pytest.mark.anyio

CLIENT_ORIGIN = "203.0.113.7"

SETTINGS_ENV_NAMES = (
    "UPSTREAM_URL",
    "CONNECT_TIMEOUT",
    "READ_TIMEOUT",
    "WRITE_TIMEOUT",
    "POOL_TIMEOUT",
)


def test_settings_defaults_work_without_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_name in SETTINGS_ENV_NAMES:
        monkeypatch.delenv(env_name, raising=False)

    settings = Settings()

    assert settings.upstream_base_url == "http://httpbin:8080"
    assert settings.connect_timeout == DEFAULT_CONNECT_TIMEOUT_SECONDS
    assert settings.read_timeout == DEFAULT_READ_TIMEOUT_SECONDS
    assert settings.write_timeout == DEFAULT_WRITE_TIMEOUT_SECONDS
    assert settings.pool_timeout == DEFAULT_POOL_TIMEOUT_SECONDS


def test_invalid_timeout_is_rejected_at_startup() -> None:
    with pytest.raises(ValidationError):
        Settings(connect_timeout=0)


async def test_shared_client_is_closed_after_shutdown(gateway_app: FastAPI) -> None:
    async with gateway_app.router.lifespan_context(gateway_app):
        shared_client = gateway_app.state.client
        assert not shared_client.is_closed

    assert shared_client.is_closed


def assert_detail_only_error(
    gateway_response: httpx.Response, expected_status: int, expected_detail: str
) -> None:
    assert gateway_response.status_code == expected_status
    assert gateway_response.json() == {"detail": expected_detail}


async def test_upstream_connect_error_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").mock(side_effect=httpx.ConnectError)

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream unavailable")


async def test_upstream_read_timeout_returns_504(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").mock(side_effect=httpx.ReadTimeout)

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(gateway_response, status.HTTP_504_GATEWAY_TIMEOUT, "upstream timeout")


async def test_upstream_decoding_error_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").mock(side_effect=httpx.DecodingError)

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream unavailable")


async def test_upstream_server_error_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").respond(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream error")


async def test_upstream_not_found_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").respond(status_code=status.HTTP_404_NOT_FOUND)

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream error")


async def test_upstream_invalid_json_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").respond(text="not json")

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(
        gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream returned invalid JSON"
    )


async def test_upstream_json_array_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").respond(json=[1, 2])

    gateway_response = await gateway_client.get("/get")

    assert_detail_only_error(
        gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream returned unexpected JSON shape"
    )


async def test_upstream_error_status_is_logged(
    gateway_client: httpx.AsyncClient,
    upstream_router: respx.Router,
    caplog: pytest.LogCaptureFixture,
) -> None:
    upstream_router.get("/get").respond(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

    await gateway_client.get("/get")

    warning_records = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert [record.event for record in warning_records] == ["upstream_error_status"]
    assert warning_records[0].fields["upstream_status"] == status.HTTP_500_INTERNAL_SERVER_ERROR


async def test_get_forwards_repeated_query_params_and_adds_patched(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_json = {"args": {"foo": ["1", "2"]}}
    upstream_route = upstream_router.get("/get").respond(json=upstream_json)

    gateway_response = await gateway_client.get("/get", params=[("foo", "1"), ("foo", "2")])

    assert gateway_response.status_code == status.HTTP_200_OK
    assert upstream_route.calls.last.request.url.params.get_list("foo") == ["1", "2"]
    assert gateway_response.json() == {**upstream_json, "patched": True}


async def test_get_overwrites_existing_patched_field(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/get").respond(json={"patched": "no"})

    gateway_response = await gateway_client.get("/get")

    assert gateway_response.status_code == status.HTTP_200_OK
    assert gateway_response.json() == {"patched": True}


async def test_post_echoes_json_body_as_form(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    request_json = {"a": [1, {"b": 2}]}
    upstream_route = upstream_router.post("/post").respond(
        json={"json": request_json, "form": {}, "origin": CLIENT_ORIGIN}
    )

    gateway_response = await gateway_client.post("/post", json=request_json)

    assert gateway_response.status_code == status.HTTP_200_OK
    assert json.loads(upstream_route.calls.last.request.content) == request_json
    assert gateway_response.json() == {"form": request_json, "origin": CLIENT_ORIGIN}


async def test_post_accepts_json_sent_with_form_content_type(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.post("/post").respond(json={"json": {"a": 1}, "origin": CLIENT_ORIGIN})

    gateway_response = await gateway_client.post(
        "/post",
        content=b'{"a": 1}',
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert gateway_response.status_code == status.HTTP_200_OK


async def test_post_accepts_json_scalar_body(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.post("/post").respond(json={"json": 5, "origin": CLIENT_ORIGIN})

    gateway_response = await gateway_client.post("/post", content=b"5")

    assert gateway_response.status_code == status.HTTP_200_OK
    assert gateway_response.json()["form"] == 5


@pytest.mark.parametrize("raw_body", [b"", b"not json", b"{"])
async def test_post_rejects_body_that_is_not_json(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router, raw_body: bytes
) -> None:
    upstream_route = upstream_router.post("/post")

    gateway_response = await gateway_client.post("/post", content=raw_body)

    assert gateway_response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert not upstream_route.called


async def test_post_upstream_answer_without_json_field_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.post("/post").respond(json={"origin": CLIENT_ORIGIN})

    gateway_response = await gateway_client.post("/post", json={"a": 1})

    assert_detail_only_error(
        gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream returned unexpected JSON shape"
    )


async def test_html_wraps_whole_word_so_keeping_case(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/html").respond(html="<p>so So also soul, so.</p>")

    gateway_response = await gateway_client.get("/html")

    assert gateway_response.status_code == status.HTTP_200_OK
    assert gateway_response.text == "<p>#so# #So# also soul, #so#.</p>"
    assert gateway_response.headers["content-type"] == "text/html; charset=utf-8"


@pytest.mark.parametrize("invalid_byte_count", ["0", "-1", "1048577", "abc"])
async def test_stream_rejects_invalid_byte_count(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router, invalid_byte_count: str
) -> None:
    gateway_response = await gateway_client.get(f"/stream/{invalid_byte_count}")

    assert gateway_response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert not upstream_router.calls


async def test_stream_accepts_largest_byte_count(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/stream-bytes/1048576").respond(content=b"abc")

    gateway_response = await gateway_client.get("/stream/1048576")

    assert gateway_response.status_code == status.HTTP_200_OK
    assert gateway_response.content == b"abc"
    assert gateway_response.headers["content-type"] == "application/octet-stream"


async def test_stream_upstream_unavailable_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/stream-bytes/10").mock(side_effect=httpx.ConnectError)

    gateway_response = await gateway_client.get("/stream/10")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream unavailable")


async def test_stream_upstream_error_status_returns_502(
    gateway_client: httpx.AsyncClient, upstream_router: respx.Router
) -> None:
    upstream_router.get("/stream-bytes/10").respond(status_code=status.HTTP_400_BAD_REQUEST)

    gateway_response = await gateway_client.get("/stream/10")

    assert_detail_only_error(gateway_response, status.HTTP_502_BAD_GATEWAY, "upstream error")
