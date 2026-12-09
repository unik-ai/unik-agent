"""The skill's stdlib upload script against a local HTTP server."""

from __future__ import annotations

import http.server
import importlib.util
import json
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote

import pytest

UPLOAD = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "unik-media"
    / "scripts"
    / "upload.py"
)


def load_upload_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("unik_upload", UPLOAD)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode, previous = (
        True,
        sys.dont_write_bytecode,
    )  # keep the skill folder clean
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


@contextmanager
def serving(
    answer: Callable[[int], tuple[int, bytes]],
) -> Iterator[tuple[str, dict[str, Any]]]:
    """One local HTTP server; `seen` gets the body, the headers and the path of the request."""
    seen: dict[str, Any] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            seen["body"], seen["headers"], seen["path"] = (
                self.rfile.read(length),
                self.headers,
                self.path,
            )
            status, body = answer(length)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


def test_upload_posts_file_with_type_and_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    upload = load_upload_module()
    source = tmp_path / "кадр.jpg"
    source.write_bytes(b"\xff\xd8" * 5000)

    with serving(
        lambda length: (
            200,
            b'{"upload_id": "u1", "kind": "photo", "size": %d}' % length,
        )
    ) as (
        base_url,
        seen,
    ):
        code = upload.main(
            [
                "upload.py",
                str(source),
                f"{base_url}/v1/uploads?token=tok",
                '{"X-Token": "abc"}',
            ]
        )

    assert code == 0
    assert seen["body"] == source.read_bytes()
    assert seen["path"] == "/v1/uploads?token=tok"
    assert seen["headers"]["Content-Type"] == "image/jpeg"
    assert seen["headers"]["X-Filename"] == quote("кадр.jpg")
    assert seen["headers"]["X-Token"] == "abc"
    assert seen["headers"].get("Expect") is None  # the body goes in one take
    assert seen["headers"].get("Transfer-Encoding") is None  # with a declared length
    assert json.loads(capsys.readouterr().out) == {
        "upload_id": "u1",
        "kind": "photo",
        "size": 10000,
    }


def test_upload_failure_reports_status_and_answer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    upload = load_upload_module()
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00" * 100)
    detail = b'{"error": "too_large", "detail": "video: over 100 MB"}'

    with serving(lambda length: (413, detail)) as (base_url, _):
        code = upload.main(
            ["upload.py", str(source), f"{base_url}/v1/uploads?token=tok"]
        )

    captured = capsys.readouterr()
    assert code == 1 and captured.out == ""
    assert captured.err == "Upload failed: too_large: video: over 100 MB (HTTP 413)\n"


def test_upload_rejects_relative_link(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    upload = load_upload_module()
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00" * 10)

    assert upload.main(["upload.py", str(source), "/v1/uploads?token=tok"]) == 2

    assert "http://" in capsys.readouterr().err


def test_upload_retries_through_curl_without_ca_certificates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = load_upload_module()
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x01" * 300)

    def no_certificates(*args: Any, **kwargs: Any) -> Any:
        raise upload.urllib.error.URLError(
            upload.ssl.SSLCertVerificationError(
                "unable to get local issuer certificate"
            )
        )

    monkeypatch.setattr(upload.urllib.request, "urlopen", no_certificates)
    answer = b'{"upload_id": "u1", "kind": "video", "size": 300}'
    with serving(lambda length: (200, answer)) as (base_url, seen):
        code = upload.main(
            [
                "upload.py",
                str(source),
                f"{base_url}/v1/uploads?token=tok",
                '{"X-Upload-Token": "t"}',
            ]
        )

    captured = capsys.readouterr()
    assert code == 0 and captured.out.strip() == answer.decode()
    assert seen["body"] == b"\x01" * 300 and seen["path"] == "/v1/uploads?token=tok"
    assert seen["headers"]["X-Filename"] == "clip.mp4"
    assert seen["headers"]["X-Upload-Token"] == "t"
