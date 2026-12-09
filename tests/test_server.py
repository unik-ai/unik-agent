"""The MCP server over a mocked REST API: the tool set of the contract and the whole job flow."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from unik_mcp.client import UnikClient
from unik_mcp.server import (
    DEFAULT_PHOTO_MB,
    DEFAULT_VIDEO_MB,
    MB,
    _resolve,
    create_server,
)

BASE = "https://api.example.com"
KEY = "uk_test"
JOB = "j1"
PAYLOAD = b"cleaned-image-bytes" * 2000
RESULTS = [
    {
        "name": "clean.jpg",
        "size": len(PAYLOAD),
        "mime": "image/jpeg",
        "url": "/v1/files/tok1",
        "expires_at": "2026-12-06T12:30:00Z",
    }
]
FEATURES = [{"key": "clean", "title": "Clean", "options": {}}]
UPDATE = "Update the plugin: claude plugin update unik@unik-agent"
OWN_VERSION = "0.2.0"  # what the tests let this server believe about itself
CONTRACT_TOOLS = [
    "account",
    "list_features",
    "list_unik_presets",
    "list_profiles",
    "set_active_profile",
    "search_city",
    "get_settings",
    "update_settings",
    "start_job",
    "job_status",
    "cancel_job",
]


def sized(path: Path, mb: float) -> Path:
    """A sparse file of the given size: no disk space, no waiting."""
    path.touch()
    os.truncate(path, int(mb * MB))
    return path


def result_json(result: Any) -> dict[str, Any]:
    assert result.content[0].type == "text"
    return json.loads(result.content[0].text)


def result_blocks(result: Any) -> list[Any]:
    """Every text block of a tool answer as JSON: a list answer is one block per item."""
    return [json.loads(block.text) for block in result.content]


class FakeAPI:
    """The REST side of the contract as far as the tests need it."""

    def __init__(self, limits: dict[str, Any] | None = None) -> None:
        self.limits = limits
        self.status = "queued"
        self.busy = False
        self.job_id = JOB
        self.plugin: dict[str, Any] | None = None  # `agent_plugin` of the gateway
        self.me_error: int | None = None  # GET /v1/me answers with this status
        self.requests: list[httpx.Request] = []
        self.uploads: list[str] = []
        self.bodies: list[dict[str, Any]] = []
        self._client: UnikClient | None = None

    def client(self) -> UnikClient:
        if self._client is None:
            self._client = UnikClient(
                BASE, KEY, transport=httpx.MockTransport(self.handle)
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.busy:
            return httpx.Response(
                409, json={"error": "busy", "detail": "A job is already running"}
            )
        path = request.url.path
        if path == "/v1/me":
            if self.me_error:
                return httpx.Response(
                    self.me_error, json={"error": "unavailable", "detail": "Try later"}
                )
            me: dict[str, Any] = {"user_id": 7, "limits": self.limits}
            if self.plugin is not None:
                me["agent_plugin"] = self.plugin
            return httpx.Response(200, json=me)
        if path == "/v1/features":
            return httpx.Response(200, json=FEATURES)
        if path == "/v1/uploads":
            self.uploads.append(request.headers["X-Filename"])
            return httpx.Response(
                200,
                json={"upload_id": f"u{len(self.uploads)}", "kind": "photo", "size": 1},
            )
        if path == "/v1/jobs" and request.method == "POST":
            self.bodies.append(json.loads(request.content))
            return httpx.Response(202, json={"job_id": JOB, "status": "queued"})
        if path == f"/v1/jobs/{self.job_id}" and request.method == "GET":
            job: dict[str, Any] = {
                "job_id": self.job_id,
                "feature": "clean",
                "status": self.status,
            }
            if self.status == "done":
                job["results"] = RESULTS
            return httpx.Response(200, json=job)
        if path == "/v1/files/tok1":
            return httpx.Response(200, content=PAYLOAD)
        if path == "/v1/unik/presets":
            return httpx.Response(
                200, json={"presets": [{"name": "gentle"}], "schema": {"sections": {}}}
            )
        if request.method == "DELETE":
            return httpx.Response(200, json={"job_id": JOB, "status": "cancelled"})
        return httpx.Response(404, json={"error": "not_found", "detail": path})


@pytest.fixture
async def api() -> AsyncIterator[FakeAPI]:
    fake = FakeAPI()
    yield fake
    await fake.close()


@pytest.mark.anyio
async def test_tool_set_matches_the_contract(api: FakeAPI) -> None:
    tools = {tool.name: tool for tool in await create_server(api.client()).list_tools()}

    assert sorted(tools) == sorted(
        CONTRACT_TOOLS
    )  # create_upload_url stays on the remote server
    assert all(tool.description for tool in tools.values())
    description = tools["start_job"].description
    assert (
        "100 MB" in description
        and "60 MB" in description
        and "60 seconds" in description
    )
    assert "2 GB" not in description


@pytest.mark.anyio
async def test_start_job_then_poll_until_done_downloads_results(
    api: FakeAPI, tmp_path: Path
) -> None:
    mcp = create_server(api.client())
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"\xff\xd8" + b"x" * 2048)

    started = result_json(
        await mcp.call_tool(
            "start_job",
            {"feature": "clean", "file": str(source), "options": {"flag": True}},
        )
    )
    assert started["job_id"] == JOB and started["status"] == "queued"
    assert "job_status" in started["next"]
    assert api.uploads == ["photo.jpg"]
    assert api.bodies == [
        {"feature": "clean", "upload_id": "u1", "options": {"flag": True}}
    ]

    api.status = "running"
    assert (
        result_json(await mcp.call_tool("job_status", {"job_id": JOB}))["status"]
        == "running"
    )
    assert (
        list(tmp_path.glob("clean*")) == []
    )  # results appear only once the job is done

    api.status = "done"
    done = result_json(await mcp.call_tool("job_status", {"job_id": JOB}))
    assert done["status"] == "done" and done["output_dir"] == str(tmp_path)
    assert [item["path"] for item in done["files"]] == [str(tmp_path / "clean.jpg")]
    assert (tmp_path / "clean.jpg").read_bytes() == PAYLOAD

    download = api.requests[-1]
    assert download.url.path == "/v1/files/tok1"
    assert "authorization" not in download.headers


@pytest.mark.anyio
async def test_job_status_saves_to_output_dir(api: FakeAPI, tmp_path: Path) -> None:
    mcp = create_server(api.client())
    api.status = "done"
    out = tmp_path / "results"

    done = result_json(
        await mcp.call_tool("job_status", {"job_id": JOB, "output_dir": str(out)})
    )

    assert [item["path"] for item in done["files"]] == [str(out / "clean.jpg")]


@pytest.mark.anyio
async def test_start_job_uploads_two_files_for_compare(
    api: FakeAPI, tmp_path: Path
) -> None:
    mcp = create_server(api.client())
    first, second = tmp_path / "a.jpg", tmp_path / "b.jpg"
    first.write_bytes(b"\xff\xd8")
    second.write_bytes(b"\xff\xd8")

    started = result_json(
        await mcp.call_tool(
            "start_job",
            {"feature": "compare", "file": str(first), "file_2": str(second)},
        )
    )

    assert started["job_id"] == JOB
    assert api.uploads == ["a.jpg", "b.jpg"]
    assert api.bodies == [
        {"feature": "compare", "upload_id": "u1", "upload_id_2": "u2"}
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("filename", "size_mb", "limits", "refused"),
    [
        ("photo.jpg", DEFAULT_PHOTO_MB, {"max_file_mb": 60, "max_video_mb": 100}, None),
        ("photo.jpg", DEFAULT_PHOTO_MB + 1, None, ("photo", "60 MB", "max_file_mb")),
        (
            "clip.mp4",
            101,
            {"max_file_mb": 60, "max_video_mb": 100},
            ("video", "100 MB", "max_video_mb"),
        ),
        ("clip.mkv", 51, {"max_video_mb": 50}, ("video", "50 MB", "max_video_mb")),
        ("clip.webm", 61, {"max_video_mb": 61}, None),
    ],
)
async def test_start_job_size_limit(
    api: FakeAPI,
    tmp_path: Path,
    filename: str,
    size_mb: float,
    limits: dict[str, Any] | None,
    refused: tuple[str, ...] | None,
) -> None:
    """A file exactly at the limit passes; above it is refused before any upload."""
    api.limits = limits
    source = sized(tmp_path / filename, size_mb)
    mcp = create_server(api.client())

    if refused is None:
        started = result_json(
            await mcp.call_tool("start_job", {"feature": "clean", "file": str(source)})
        )
        assert started["job_id"] == JOB and api.uploads == [filename]
        return

    with pytest.raises(ToolError) as info:
        await mcp.call_tool("start_job", {"feature": "clean", "file": str(source)})
    assert filename in str(info.value)
    assert all(part in str(info.value) for part in refused)
    assert [request.url.path for request in api.requests] == [
        "/v1/me"
    ]  # nothing uploaded


@pytest.mark.anyio
async def test_start_job_checks_both_files_before_uploading(
    api: FakeAPI, tmp_path: Path
) -> None:
    mcp = create_server(api.client())
    small = tmp_path / "mine.jpg"
    small.write_bytes(b"\xff\xd8")
    large = sized(tmp_path / "theirs.mp4", DEFAULT_VIDEO_MB + 1)

    with pytest.raises(ToolError, match="theirs.mp4 is too large"):
        await mcp.call_tool(
            "start_job",
            {"feature": "compare", "file": str(small), "file_2": str(large)},
        )

    assert [request.url.path for request in api.requests] == ["/v1/me"]


@pytest.mark.anyio
async def test_expected_failures_reach_the_model_as_text(
    api: FakeAPI, tmp_path: Path
) -> None:
    mcp = create_server(api.client())
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"\xff\xd8")

    with pytest.raises(ToolError, match="File not found"):
        await mcp.call_tool(
            "start_job", {"feature": "clean", "file": str(tmp_path / "no.jpg")}
        )

    api.busy = True
    with pytest.raises(ToolError, match=r"busy: A job is already running \(HTTP 409\)"):
        await mcp.call_tool("start_job", {"feature": "clean", "file": str(source)})


@pytest.mark.anyio
async def test_cancel_job(api: FakeAPI) -> None:
    mcp = create_server(api.client())

    cancelled = result_json(await mcp.call_tool("cancel_job", {"job_id": JOB}))

    assert cancelled["status"] == "cancelled"
    assert api.requests[-1].method == "DELETE"


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["job_status", "cancel_job"])
async def test_job_id_stays_one_path_segment(api: FakeAPI, tool: str) -> None:
    """A job id is one path segment whatever it holds: `?` and `/` never change the route."""
    mcp = create_server(api.client())
    api.job_id = "a/b?c"

    result_json(await mcp.call_tool(tool, {"job_id": "a/b?c"}))

    assert str(api.requests[-1].url) == f"{BASE}/v1/jobs/a%2Fb%3Fc"


def test_relative_path_follows_the_project_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))

    assert _resolve("photo.jpg") == tmp_path / "photo.jpg"
    assert _resolve(str(tmp_path / "out")) == tmp_path / "out"  # absolute: as is

    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    assert _resolve("photo.jpg") == Path("photo.jpg")  # the folder of the server itself


@pytest.mark.anyio
async def test_relative_file_and_output_dir_follow_the_project_folder(
    api: FakeAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mcp = create_server(api.client())
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8")

    started = result_json(
        await mcp.call_tool("start_job", {"feature": "clean", "file": "photo.jpg"})
    )
    assert started["job_id"] == JOB and api.uploads == ["photo.jpg"]

    api.status = "done"
    done = result_json(
        await mcp.call_tool("job_status", {"job_id": JOB, "output_dir": "results"})
    )
    assert done["output_dir"] == str(tmp_path / "results")
    assert (tmp_path / "results" / "clean.jpg").read_bytes() == PAYLOAD


@pytest.mark.anyio
async def test_repeated_job_status_returns_saved_files_without_downloading_again(
    api: FakeAPI, tmp_path: Path
) -> None:
    """Only what this server saved for the job counts as downloaded; other files stay."""
    mcp = create_server(api.client())
    api.status = "done"
    out = tmp_path / "results"
    out.mkdir()
    (out / "clean.jpg").write_bytes(
        PAYLOAD
    )  # a result of another job: same name and size

    first = result_json(
        await mcp.call_tool("job_status", {"job_id": JOB, "output_dir": str(out)})
    )
    second = result_json(
        await mcp.call_tool("job_status", {"job_id": JOB, "output_dir": str(out)})
    )

    assert [item["path"] for item in first["files"]] == [str(out / "clean (1).jpg")]
    assert second["files"] == first["files"]
    assert sorted(item.name for item in out.iterdir()) == ["clean (1).jpg", "clean.jpg"]
    downloads = [
        request for request in api.requests if request.url.path == "/v1/files/tok1"
    ]
    assert len(downloads) == 1


@pytest.mark.anyio
async def test_list_unik_presets_reads_the_gateway(api: FakeAPI) -> None:
    mcp = create_server(api.client())

    answer = result_json(await mcp.call_tool("list_unik_presets", {}))

    assert answer["presets"][0]["name"] == "gentle" and "schema" in answer
    assert api.requests[-1].method == "GET"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("version", "update", "expected"),
    [
        ("0.3.0", UPDATE, UPDATE),  # the gateway is ahead
        ("0.3", UPDATE, UPDATE),  # also when the gateway writes the version short
        ("0.2.0", UPDATE, None),  # the same version
        ("0.2", UPDATE, None),  # the same version, written short
        ("0.1.0", UPDATE, None),  # this server is ahead
        (None, UPDATE, None),  # an older gateway without the field
        ("soon", UPDATE, None),  # a version that does not parse
        ("0.3.0", "", None),  # nothing to tell the user
    ],
)
async def test_plugin_update_appears_only_when_the_server_is_older(
    api: FakeAPI,
    monkeypatch: pytest.MonkeyPatch,
    version: str | None,
    update: str,
    expected: str | None,
) -> None:
    """The hint takes the place of `agent_plugin` in account and rides along with the features."""
    monkeypatch.setattr("unik_mcp.server.__version__", OWN_VERSION)
    api.plugin = None if version is None else {"version": version, "update": update}
    mcp = create_server(api.client())

    account = result_json(await mcp.call_tool("account", {}))
    assert account.get("plugin_update") == expected
    assert account.get("user_id") == 7 and "agent_plugin" not in account

    answer = result_blocks(await mcp.call_tool("list_features", {}))
    if expected:  # the hint makes one object of the whole answer
        assert answer == [{"features": FEATURES, "plugin_update": expected}]
    else:  # a list answer reaches the model as one text block per feature
        assert answer == FEATURES


@pytest.mark.anyio
async def test_list_features_answers_even_when_the_version_check_fails(
    api: FakeAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`/v1/me` of the check may fail: the features still arrive, without a hint."""
    monkeypatch.setattr("unik_mcp.server.__version__", OWN_VERSION)
    api.plugin = {"version": "0.3.0", "update": UPDATE}
    api.me_error = 503
    mcp = create_server(api.client())

    assert result_blocks(await mcp.call_tool("list_features", {})) == FEATURES

    with pytest.raises(ToolError, match="HTTP 503"):  # account itself still reports it
        await mcp.call_tool("account", {})
