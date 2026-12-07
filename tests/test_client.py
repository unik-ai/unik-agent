"""REST client over an in-memory transport: auth, errors, streaming upload, download."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from unik_mcp.client import (
    API_KEY_ENV,
    API_URL_ENV,
    CHUNK_SIZE,
    UnikAPIError,
    UnikClient,
    UnikConfigError,
    UnikError,
    UnikNetworkError,
    safe_name,
    unused_path,
)

BASE = "https://api.example.com"
KEY = "uk_test"

Responder = Callable[[httpx.Request], httpx.Response]


@asynccontextmanager
async def fake_api(
    responder: Responder,
) -> AsyncIterator[tuple[UnikClient, list[httpx.Request]]]:
    """A client whose every request goes to `responder`; `seen` keeps the requests."""
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responder(request)

    client = UnikClient(BASE, KEY, transport=httpx.MockTransport(handle))
    try:
        yield client, seen
    finally:
        await client.aclose()


@pytest.mark.anyio
async def test_request_sends_bearer_token_and_json_body() -> None:
    async with fake_api(lambda request: httpx.Response(200, json={"ok": True})) as (
        client,
        seen,
    ):
        assert await client.request("PUT", "/v1/settings", json_body={"a": 1}) == {
            "ok": True
        }

    request = seen[0]
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert str(request.url) == f"{BASE}/v1/settings"
    assert json.loads(request.content) == {"a": 1}
    assert KEY not in str(request.url)  # the key travels in the header only


@pytest.mark.anyio
async def test_api_error_carries_code_detail_and_retry_after() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"error": "rate_limited", "detail": "Too many requests"},
            headers={"Retry-After": "30"},
        )

    async with fake_api(responder) as (client, _):
        with pytest.raises(UnikAPIError) as info:
            await client.request("GET", "/v1/features")

    error = info.value
    assert (error.status, error.code, error.detail, error.retry_after) == (
        429,
        "rate_limited",
        "Too many requests",
        "30",
    )
    assert str(error) == "rate_limited: Too many requests (HTTP 429, retry after 30 s)"


@pytest.mark.anyio
async def test_api_error_of_other_shape_shows_raw_body() -> None:
    async with fake_api(
        lambda request: httpx.Response(502, text="<html>Bad gateway</html>")
    ) as (client, _):
        with pytest.raises(UnikAPIError) as info:
            await client.request("GET", "/v1/features")

    assert info.value.code is None
    assert "<html>Bad gateway</html>" in str(info.value)


@pytest.mark.anyio
async def test_unreachable_api_becomes_network_error() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with fake_api(responder) as (client, _):
        with pytest.raises(UnikNetworkError, match=f"Cannot reach {BASE}"):
            await client.request("GET", "/v1/features")


@pytest.mark.anyio
async def test_upload_streams_file_from_disk(tmp_path: Path) -> None:
    payload = b"\xff\xd8" + b"0" * (2 * CHUNK_SIZE)
    source = tmp_path / "отпуск фото.jpg"
    source.write_bytes(payload)

    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"upload_id": "u1", "kind": "photo", "size": len(request.content)}
        )

    async with fake_api(responder) as (client, seen):
        answer = await client.upload_file(source)

    assert answer == {"upload_id": "u1", "kind": "photo", "size": len(payload)}
    request = seen[0]
    assert request.method == "POST" and request.url.path == "/v1/uploads"
    assert request.headers["X-Filename"] == quote("отпуск фото.jpg")
    assert request.headers["Content-Type"] == "image/jpeg"
    assert "content-length" not in request.headers  # sent in chunks, never held whole


@pytest.mark.anyio
async def test_download_writes_file_without_authorization(tmp_path: Path) -> None:
    payload = b"result" * 50000

    async with fake_api(lambda request: httpx.Response(200, content=payload)) as (
        client,
        seen,
    ):
        target = tmp_path / "out" / "clean.jpg"
        size = await client.download(
            "/v1/files/tok1", target, expected_size=len(payload)
        )

    assert size == len(payload) and target.read_bytes() == payload
    request = seen[0]
    assert "authorization" not in request.headers  # the link carries its own token
    assert str(request.url) == f"{BASE}/v1/files/tok1"
    assert [item.name for item in target.parent.iterdir()] == [
        "clean.jpg"
    ]  # no .part left


@pytest.mark.anyio
async def test_download_with_wrong_size_leaves_no_file(tmp_path: Path) -> None:
    async with fake_api(lambda request: httpx.Response(200, content=b"short")) as (
        client,
        _,
    ):
        with pytest.raises(UnikError, match="Incomplete download"):
            await client.download(
                "/v1/files/tok1", tmp_path / "clean.jpg", expected_size=100
            )

    assert list(tmp_path.iterdir()) == []


class CountingStream(httpx.AsyncByteStream):
    """Serves fixed pieces and counts how many were pulled from it."""

    def __init__(self, pieces: list[bytes]) -> None:
        self.pieces = pieces
        self.pulled = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for piece in self.pieces:
            self.pulled += 1
            yield piece


@pytest.mark.anyio
async def test_download_stops_as_soon_as_the_announced_size_is_exceeded(
    tmp_path: Path,
) -> None:
    stream = CountingStream([b"\x00" * CHUNK_SIZE] * 6)
    async with fake_api(lambda request: httpx.Response(200, stream=stream)) as (
        client,
        _,
    ):
        with pytest.raises(UnikError, match="longer than the announced"):
            await client.download(
                "/v1/files/tok1", tmp_path / "clean.jpg", expected_size=2 * CHUNK_SIZE
            )

    assert stream.pulled == 3  # the third piece crosses the line: the rest is not read
    assert list(tmp_path.iterdir()) == []


@pytest.mark.anyio
async def test_download_result_never_touches_existing_files(tmp_path: Path) -> None:
    """A same-named file of the announced size belongs to another job until proven otherwise."""
    existing = tmp_path / "clean.jpg"
    existing.write_bytes(b"old")

    async with fake_api(lambda request: httpx.Response(200, content=b"new")) as (
        client,
        _,
    ):
        path = await client.download_result(
            {"name": "clean.jpg", "size": 3, "url": "/f/a"}, tmp_path
        )

    assert path == tmp_path / "clean (1).jpg" and path.read_bytes() == b"new"
    assert existing.read_bytes() == b"old"


@pytest.mark.anyio
async def test_from_env_requires_key_and_url() -> None:
    with pytest.raises(UnikConfigError) as missing:
        UnikClient.from_env({})
    assert API_KEY_ENV in str(missing.value) and API_URL_ENV in str(missing.value)

    with pytest.raises(UnikConfigError):
        UnikClient.from_env({API_KEY_ENV: KEY, API_URL_ENV: "api.example.com"})

    client = UnikClient.from_env({API_KEY_ENV: KEY, API_URL_ENV: f"{BASE}/"})
    try:
        assert client.base_url == BASE
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("a/b\\c:d.mp4", "c_d.mp4"),
        ("  .  ", "file"),
        ("clip.", "clip"),
        ("x" * 300 + ".jpg", "x" * 116 + ".jpg"),
    ],
)
def test_safe_name(name: str, expected: str) -> None:
    assert safe_name(name) == expected


def test_unused_path_adds_a_counter(tmp_path: Path) -> None:
    (tmp_path / "clean.jpg").write_bytes(b"a")

    assert unused_path(tmp_path, "clean.jpg") == tmp_path / "clean (1).jpg"
    assert unused_path(tmp_path, "new.jpg") == tmp_path / "new.jpg"
