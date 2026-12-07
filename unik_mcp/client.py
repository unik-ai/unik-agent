"""HTTP client for the Unik REST API (`/v1`).

Carries the transport side of the API contract: Bearer auth with the personal key,
JSON calls, file upload streamed from disk, result download streamed to disk.
Nothing here knows about MCP.
"""

from __future__ import annotations

import mimetypes
import os
import re
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import httpx

API_KEY_ENV = "UNIK_API_KEY"  # personal key issued by the bot
API_URL_ENV = "UNIK_API_URL"  # public API address, e.g. https://app.api-unik.ru
CHUNK_SIZE = 1024 * 1024  # files move in pieces of this size, never whole in memory
MAX_ERROR_TEXT = 300  # how much of a non-JSON error body reaches the message
MAX_NAME_LENGTH = 120  # limit for a result file name on disk

_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


class UnikError(Exception):
    """A failure the model or the user can act on. The message is ready to show and never holds the key."""


class UnikConfigError(UnikError):
    """A required environment variable is missing or malformed."""


class UnikNetworkError(UnikError):
    """The API could not be reached."""


class UnikAPIError(UnikError):
    """The API answered with an error status: `{"error": "<code>", "detail": "<text>"}`."""

    def __init__(
        self,
        status: int,
        code: str | None,
        detail: str | None,
        retry_after: str | None = None,
    ) -> None:
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after = retry_after
        # The contract's shape `<code>: <detail>`; the HTTP status follows in brackets.
        text = ": ".join(part for part in (code, detail) if part)
        status = f"HTTP {status}" + (
            f", retry after {retry_after} s" if retry_after else ""
        )
        super().__init__(f"{text} ({status})" if text else status)


def safe_name(name: str, max_length: int = MAX_NAME_LENGTH) -> str:
    """Turn a server-supplied file name into one that is safe for the local file system.

    Keeps only the base name, replaces characters that Windows or POSIX reject, bounds the
    length. The result is never empty and never contains a path separator.
    """
    stem, suffix = os.path.splitext(name.replace("\\", "/").rsplit("/", 1)[-1])
    suffix = _UNSAFE_CHARS.sub("", suffix)
    if (
        len(suffix) > max_length // 2
    ):  # too long to be an extension: keep it as part of the name
        stem, suffix = stem + suffix, ""
    stem = _UNSAFE_CHARS.sub("_", stem).strip(" .") or "file"
    return (stem[: max_length - len(suffix)] + suffix).strip(" .") or "file"


def unused_path(directory: Path, name: str) -> Path:
    """A path in `directory` that does not exist yet: name, then "name (1)", "name (2)"…"""
    candidate = directory / name
    stem, suffix = os.path.splitext(name)
    counter = 0
    while candidate.exists():
        counter += 1
        candidate = directory / f"{stem} ({counter}){suffix}"
    return candidate


def header_filename(name: str) -> str:
    """X-Filename value. HTTP headers are ASCII, so other scripts travel percent-encoded."""
    try:
        name.encode("ascii")
    except UnicodeEncodeError:
        return quote(name)
    return name


def content_type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def api_error(response: httpx.Response) -> UnikAPIError:
    """An error response as one exception with the contract's error code and human-readable detail."""
    code = detail = None
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("error") is not None:
        code = str(body["error"])
        detail = str(body["detail"]) if body.get("detail") is not None else None
    else:  # not the contract's shape: show the raw body
        detail = response.text[:MAX_ERROR_TEXT].strip() or None
    return UnikAPIError(
        response.status_code, code, detail, response.headers.get("Retry-After")
    )


def decode_json(response: httpx.Response) -> Any:
    """A successful JSON response; `None` when the body is empty."""
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        raise UnikError(
            f"The API returned a non-JSON response to {response.request.url.path}."
        ) from None


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    async with await anyio.open_file(path, "rb") as file:
        while chunk := await file.read(CHUNK_SIZE):
            yield chunk


class UnikClient:
    """REST client behind the MCP tools. Every method is a coroutine and raises UnikError on failure."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # The key lives only in this client-wide header; result links are fetched without it.
        self._http = httpx.AsyncClient(
            base_url=f"{self.base_url}/",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=transport,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> UnikClient:
        """Build the client from UNIK_API_KEY and UNIK_API_URL."""
        env = os.environ if env is None else env
        api_key = env.get(API_KEY_ENV, "").strip()
        base_url = env.get(API_URL_ENV, "").strip()
        missing = [
            name
            for name, value in ((API_KEY_ENV, api_key), (API_URL_ENV, base_url))
            if not value
        ]
        if missing:
            raise UnikConfigError(
                f"Не задана переменная окружения: {', '.join(missing)}. "
                f"{API_KEY_ENV} — личный ключ из бота (меню → «Подключить к ИИ»), "
                f"{API_URL_ENV} — адрес API, например https://app.api-unik.ru."
            )
        if not base_url.startswith(("http://", "https://")):
            raise UnikConfigError(
                f"{API_URL_ENV} должна начинаться с http:// или https://, получено: {base_url!r}."
            )
        return cls(base_url, api_key)

    async def aclose(self) -> None:
        await self._http.aclose()

    def _unreachable(self, exc: httpx.HTTPError) -> UnikNetworkError:
        return UnikNetworkError(f"Cannot reach {self.base_url}: {exc}")

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> Any:
        """One JSON call. Returns the decoded response, or `None` for an empty body."""
        response = await self._request(method, path, params=params, json=json_body)
        if response.is_error:
            raise api_error(response)
        return decode_json(response)

    async def upload_file(self, path: Path) -> dict[str, Any]:
        """`POST /v1/uploads` with the file streamed from disk. Returns `{upload_id, kind, size}`."""
        name = path.name
        response = await self._request(
            "POST",
            "/v1/uploads",
            headers={
                "X-Filename": header_filename(name),
                "Content-Type": content_type(name),
            },
            content=_chunks(path),
        )
        if response.is_error:
            raise api_error(response)
        return decode_json(response)

    async def download(
        self, url: str, target: Path, *, expected_size: int | None = None
    ) -> int:
        """Stream one result link to `target`. The file appears whole or not at all.

        Result links carry their own token (30 min), so the API key is not sent with them.
        """
        request = self._http.build_request("GET", url)
        del request.headers["Authorization"]
        try:
            response = await self._http.send(request, stream=True)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        part = target.with_name(target.name + ".part")
        size = 0
        try:
            if response.is_error:
                await response.aread()
                raise api_error(response)
            target.parent.mkdir(parents=True, exist_ok=True)
            async with await anyio.open_file(part, "wb") as file:
                async for chunk in response.aiter_bytes(CHUNK_SIZE):
                    if expected_size is not None and size + len(chunk) > expected_size:
                        raise UnikError(
                            f"Download of {target.name} is longer than the announced "
                            f"{expected_size} bytes."
                        )
                    await file.write(chunk)
                    size += len(chunk)
            if expected_size is not None and size != expected_size:
                raise UnikError(
                    f"Incomplete download of {target.name}: received {size} of {expected_size} bytes."
                )
            part.replace(target)
        finally:
            await response.aclose()
            part.unlink(missing_ok=True)  # nothing to remove after a successful rename
        return size

    async def download_result(self, result: dict[str, Any], output_dir: Path) -> Path:
        """Save one entry of a finished job's `results` under `output_dir` and return the path.

        Never touches files that are already there: a taken name gets " (1)", " (2)"… Which of
        them this client saved for the same job is for the caller to remember.
        """
        name = safe_name(str(result.get("name") or ""))
        expected = result.get("size")
        expected = expected if isinstance(expected, int) else None
        target = unused_path(output_dir, name)
        await self.download(str(result["url"]), target, expected_size=expected)
        return target
