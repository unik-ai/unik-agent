#!/usr/bin/env python3
"""Upload one file to an upload link of the Unik API (the answer of create_upload_url).

    python3 upload.py FILE URL ['{"Header": "value"}']

The link already carries the upload token, so no API key is needed. On success the script prints
the API answer ({"upload_id": ..., "kind": ..., "size": ...}); on failure it prints the refusal
in the contract's form `<code>: <detail>` with the HTTP status in brackets to stderr and exits
with code 1. Standard library only; when Python cannot verify the server certificate (python.org
builds on macOS before "Install Certificates"), the upload is retried through curl, which uses the
system certificate store. Verification stays on.
"""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from functools import partial
from pathlib import Path
from urllib.parse import quote

CHUNK = 1024 * 1024  # the body is read from disk in pieces of this size
TIMEOUT = 600  # seconds for one network operation; a large video takes a while
USER_AGENT = "unik-media-upload/1.0"


def upload_headers(filename: str, extra: dict[str, str]) -> dict[str, str]:
    """Type and name of the file plus the headers of the upload link; the link's headers win."""
    try:
        ascii_name = filename.encode("ascii").decode()
    except UnicodeEncodeError:
        ascii_name = quote(
            filename
        )  # HTTP headers are ASCII: other scripts travel percent-encoded
    headers = {
        "Content-Type": mimetypes.guess_type(filename)[0] or "application/octet-stream",
        "X-Filename": ascii_name,
        "User-Agent": USER_AGENT,
    }
    headers.update(extra)
    return headers


def refusal(status: int, body: str) -> str:
    """`<code>: <detail>` of the contract with the HTTP status in brackets; other bodies as is."""
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    if isinstance(answer, dict) and answer.get("error"):
        code, detail = str(answer["error"]), answer.get("detail")
        return (
            f"{code}: {detail} (HTTP {status})" if detail else f"{code} (HTTP {status})"
        )
    return f"HTTP {status} {body[:500]}"


def cert_failure(exc: BaseException) -> bool:
    """Python has no CA certificates to check the server with: the network and the server are fine."""
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ssl.SSLCertVerificationError)


def curl_upload(path: Path, url: str, headers: dict[str, str]) -> int | None:
    """The same upload through curl, streamed from disk; None when curl is missing."""
    curl = shutil.which("curl")
    if curl is None:
        return None
    command = [curl, "--silent", "--show-error", "--max-time", str(TIMEOUT)]
    command += ["--request", "POST", "--upload-file", str(path.resolve())]
    command += ["--write-out", "\n%{http_code}"]
    for name, value in headers.items():
        if name != "Content-Length":  # curl sets it from the file
            command += ["--header", f"{name}: {value}"]
    run = subprocess.run([*command, url], capture_output=True, text=True, check=False)
    if run.returncode != 0:
        print(f"Upload failed: curl: {run.stderr.strip()}", file=sys.stderr)
        return 1
    body, _, status = run.stdout.rpartition("\n")
    if not status.isdigit() or int(status) >= 400:
        print(
            f"Upload failed: {refusal(int(status or 0), body.strip())}", file=sys.stderr
        )
        return 1
    print(body)
    return 0


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(
            'Usage: python3 upload.py FILE URL [\'{"Header": "value"}\']',
            file=sys.stderr,
        )
        return 2
    path, url = Path(argv[1]), argv[2]
    try:
        extra = json.loads(argv[3]) if len(argv) == 4 else {}
    except ValueError:
        print("The third argument must be a JSON object with headers.", file=sys.stderr)
        return 2
    if not isinstance(extra, dict) or not all(
        isinstance(value, str) for value in extra.values()
    ):
        print(
            "The third argument must be a JSON object with string values.",
            file=sys.stderr,
        )
        return 2
    if not url.startswith(("http://", "https://")):
        print("The upload url must start with http:// or https://.", file=sys.stderr)
        return 2
    headers: dict[str, str] = {}
    try:
        with open(path, "rb") as file:
            # The length is declared by hand: an iterator alone would go chunked. It has
            # to ride in the constructor, because `data` set later drops this header.
            headers = upload_headers(path.name, extra)
            headers["Content-Length"] = str(os.fstat(file.fileno()).st_size)
            request = urllib.request.Request(
                url,
                data=iter(partial(file.read, CHUNK), b""),
                method="POST",
                headers=headers,
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                print(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace").strip()
        print(f"Upload failed: {refusal(exc.code, body)}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        if cert_failure(exc):
            code = curl_upload(path, url, headers)
            if code is not None:
                return code
        print(f"Upload failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
