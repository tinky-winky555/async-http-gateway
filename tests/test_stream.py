"""Streaming through a live gateway server."""

import asyncio
import logging
from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from fastapi import status

from app.log import LOGGER_NAME

pytestmark = pytest.mark.anyio

STREAM_BYTE_COUNT = 1024
FIRST_CHUNK = b"first chunk"
FIRST_CHUNK_TIMEOUT_SECONDS = 2.0
UPSTREAM_CLOSE_TIMEOUT_SECONDS = 2.0


class BlockingUpstreamStream(httpx.AsyncByteStream):
    """Upstream body: one chunk, then waits for release or fails."""

    def __init__(self, *, fails_after_first_chunk: bool = False) -> None:
        self.released = asyncio.Event()
        self.closed = asyncio.Event()
        self.fails_after_first_chunk = fails_after_first_chunk

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield FIRST_CHUNK
        if self.fails_after_first_chunk:
            raise httpx.ReadError("upstream connection lost")
        await self.released.wait()

    async def aclose(self) -> None:
        self.closed.set()


def mock_upstream_stream(
    upstream_router: respx.Router, upstream_stream: BlockingUpstreamStream
) -> None:
    upstream_router.get(f"/stream-bytes/{STREAM_BYTE_COUNT}").mock(
        return_value=httpx.Response(status.HTTP_200_OK, stream=upstream_stream)
    )


async def test_stream_sends_first_chunk_before_upstream_finishes(
    live_gateway_url: str, upstream_router: respx.Router
) -> None:
    upstream_stream = BlockingUpstreamStream()
    mock_upstream_stream(upstream_router, upstream_stream)

    async with httpx.AsyncClient(base_url=live_gateway_url) as test_client:
        async with test_client.stream("GET", f"/stream/{STREAM_BYTE_COUNT}") as gateway_response:
            gateway_chunks = gateway_response.aiter_raw()
            async with asyncio.timeout(FIRST_CHUNK_TIMEOUT_SECONDS):
                first_chunk = await anext(gateway_chunks)

            assert gateway_response.status_code == status.HTTP_200_OK
            assert gateway_response.headers["content-type"] == "application/octet-stream"
            assert gateway_response.headers["transfer-encoding"] == "chunked"
            assert first_chunk == FIRST_CHUNK
            assert not upstream_stream.released.is_set()


async def test_upstream_failure_mid_stream_aborts_client_connection(
    live_gateway_url: str, upstream_router: respx.Router, caplog: pytest.LogCaptureFixture
) -> None:
    upstream_stream = BlockingUpstreamStream(fails_after_first_chunk=True)
    mock_upstream_stream(upstream_router, upstream_stream)

    async with httpx.AsyncClient(base_url=live_gateway_url) as test_client:
        with pytest.raises(httpx.RemoteProtocolError):
            await test_client.get(f"/stream/{STREAM_BYTE_COUNT}")

    async with asyncio.timeout(UPSTREAM_CLOSE_TIMEOUT_SECONDS):
        await upstream_stream.closed.wait()
    stream_error_records = [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "upstream_stream_error"
    ]
    assert [record.levelno for record in stream_error_records] == [logging.WARNING]


async def test_client_disconnect_closes_upstream(
    live_gateway_url: str, upstream_router: respx.Router, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    upstream_stream = BlockingUpstreamStream()
    mock_upstream_stream(upstream_router, upstream_stream)

    async with httpx.AsyncClient(base_url=live_gateway_url) as test_client:
        async with test_client.stream("GET", f"/stream/{STREAM_BYTE_COUNT}") as gateway_response:
            await anext(gateway_response.aiter_raw())

    async with asyncio.timeout(UPSTREAM_CLOSE_TIMEOUT_SECONDS):
        await upstream_stream.closed.wait()
    assert "client_disconnected" in [getattr(record, "event", None) for record in caplog.records]
