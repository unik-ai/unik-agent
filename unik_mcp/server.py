"""Local MCP server (stdio): the fixed tool set of the API contract on top of the REST client.

Every tool answers at once and never waits for a job; the model polls `job_status`, because
clients such as Codex cut a tool call at 60 seconds.
"""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import quote

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from unik_mcp import __version__
from unik_mcp.client import UnikClient, UnikConfigError, UnikError, content_type

SERVER_NAME = "unik"
INSTRUCTIONS = (
    "Unik media processing. Flow: account before paid work (subscription, balance, limits), "
    "then list_features for feature keys and options, then the file (local server: a path in "
    "start_job; remote server: create_upload_url, then the upload), then start_job, then "
    "job_status every 5-10 seconds until the job is done. One job at a time. Feature keys, "
    "options and presets come only from the answers of these tools. For unik, call "
    "list_unik_presets: a mode named in words (gentle, for TikTok) is a preset there. "
    "Never print the API key."
)
POLL_HINT = (
    "Call job_status every 5-10 seconds until status is done, failed or cancelled."
)
READ_ONLY = ToolAnnotations(read_only_hint=True)
MB = 1024 * 1024  # the API measures megabytes in bytes of 1024 * 1024, like the bot
DEFAULT_VIDEO_MB = 100  # video limit until the account limits carry max_video_mb
DEFAULT_PHOTO_MB = 60  # photo limit until the account limits carry max_file_mb
VIDEO_EXTENSIONS = frozenset(
    {  # videos whose type the system table does not know
        ".mp4",
        ".m4v",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".ts",
        ".mts",
        ".m2ts",
        ".mpg",
        ".mpeg",
        ".flv",
        ".wmv",
        ".asf",
        ".ogg",
        ".ogv",
    }
)


def _readable_errors(
    fn: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    """Expected failures reach the model as ToolError text instead of a generic crash message."""

    @wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return await fn(*args, **kwargs)
        except (UnikError, OSError) as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def _resolve(raw: str) -> Path:
    """Absolute path for what the agent passed: `~` and paths relative to the project folder work."""
    path = Path(raw).expanduser()
    if not path.is_absolute() and os.environ.get("CLAUDE_PROJECT_DIR"):
        path = Path(os.environ["CLAUDE_PROJECT_DIR"]) / path
    return path


def _source(raw: str) -> Path:
    path = _resolve(raw)
    if not path.is_file():
        raise ToolError(f"File not found: {path}")
    return path


async def _limits(client: UnikClient) -> dict[str, Any]:
    limits = await client.request("GET", "/v1/me")
    limits = limits.get("limits") if isinstance(limits, dict) else None
    return limits if isinstance(limits, dict) else {}


def _version(text: object) -> tuple[int, ...] | None:
    """`X.Y.Z` as numbers to compare; anything else is `None`."""
    parts = str(text).split(".")
    return tuple(map(int, parts)) if all(part.isdecimal() for part in parts) else None


def _plugin_update(me: Any) -> str | None:
    """The update hint from the gateway's `GET /v1/me` answer when this server is older than the
    gateway expects, else `None`.

    `agent_plugin` leaves `me` together with the hint, so that the model sees the hint only when
    it applies. A missing field, a version other than `X.Y.Z` or a new enough server give `None`.
    """
    plugin = me.pop("agent_plugin", None) if isinstance(me, dict) else None
    gateway = _version(plugin.get("version")) if isinstance(plugin, dict) else None
    own = _version(__version__)
    if gateway is None or own is None:
        return None
    # `0.2` and `0.2.0` are one version: each side grows with zeros to the length of the other.
    if own + (0,) * len(gateway) >= gateway + (0,) * len(own):
        return None
    hint = plugin.get("update")
    return hint if isinstance(hint, str) and hint else None


async def _gateway_update(client: UnikClient) -> str | None:
    """The update hint for a tool that does not read `/v1/me` itself. A failed check is no news."""
    try:
        return _plugin_update(await client.request("GET", "/v1/me"))
    except UnikError:
        return None


def _is_video(path: Path) -> bool:
    return (
        content_type(path.name).startswith("video/")
        or path.suffix.lower() in VIDEO_EXTENSIONS
    )


def _check_size(path: Path, limits: dict[str, Any]) -> None:
    """Refuse an oversized file before a single byte leaves this computer."""
    video = _is_video(path)
    key, default = (
        ("max_video_mb", DEFAULT_VIDEO_MB)
        if video
        else ("max_file_mb", DEFAULT_PHOTO_MB)
    )
    limit = limits.get(key)
    limit_mb = limit if isinstance(limit, (int, float)) and limit > 0 else default
    size_mb = path.stat().st_size / MB
    if size_mb > limit_mb:
        raise ToolError(
            f"{path.name} is too large: {size_mb:.1f} MB, the limit for "
            f"{'video' if video else 'photo'} is {limit_mb:g} MB (account -> limits.{key}). "
            "Compress or trim the file and try again."
        )


def create_server(client: UnikClient) -> MCPServer:
    """The MCP server with all tools bound to one REST client."""
    source_dirs: dict[str, Path] = {}  # job_id → folder of the uploaded file
    saved_paths: dict[str, dict[int, Path]] = {}  # job_id → path of each saved result

    @asynccontextmanager
    async def lifespan(server: MCPServer) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await client.aclose()

    mcp = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS, lifespan=lifespan)

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def account() -> Any:
        """Show the account: user_id, subscription, free tries left, Unik access, balance_cents and limits
        (max_file_mb, max_video_mb, video_max_seconds, unik_max_seconds). Check it before starting paid work.
        `plugin_update` appears only while this server is older than the gateway expects: show its
        text to the user.
        """
        me = await client.request("GET", "/v1/me")
        update = _plugin_update(me)
        return {**me, "plugin_update": update} if update else me

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def list_features() -> Any:
        """List the processing features: key, title, input kinds (photo, video), payment type, price and options.
        The only source of valid feature keys and option names for start_job. While this server is
        older than the gateway expects, the answer is `{features: [...], plugin_update: <text>}`
        instead: show the text to the user.
        """
        features = await client.request("GET", "/v1/features")
        update = await _gateway_update(client)
        return {"features": features, "plugin_update": update} if update else features

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def list_unik_presets() -> Any:
        """Presets of the unik feature and the schema of its custom settings. `presets`: name (the
        `preset` option of start_job), title, summary, note, settings the preset changes. `schema`:
        sections -> params with type, min, max, default, hint: keys for the `settings` option as
        {section: {param: value}}.
        """
        return await client.request("GET", "/v1/unik/presets")

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def list_profiles() -> Any:
        """List the device profiles of the account and show which one is active. The clean feature applies it."""
        return await client.request("GET", "/v1/profiles")

    @mcp.tool(structured_output=False)
    @_readable_errors
    async def set_active_profile(profile_id: str | int) -> Any:
        """Make a device profile active. The clean feature applies it to new files."""
        return await client.request(
            "POST", "/v1/profiles/active", json_body={"profile_id": profile_id}
        )

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def search_city(query: str) -> Any:
        """Find a city by name. Returns candidates with name, country, latitude and longitude for the geo settings."""
        return await client.request("GET", "/v1/geo/search", params={"q": query})

    @mcp.tool(structured_output=False, annotations=READ_ONLY)
    @_readable_errors
    async def get_settings() -> Any:
        """Show the processing settings of the account: toggles used by clean, video style, photo session mode."""
        return await client.request("GET", "/v1/settings")

    @mcp.tool(structured_output=False)
    @_readable_errors
    async def update_settings(changes: dict[str, Any]) -> Any:
        """Change processing settings. `changes` holds only the keys to update, named as get_settings returns them."""
        return await client.request("PUT", "/v1/settings", json_body=changes)

    @mcp.tool(structured_output=False)
    @_readable_errors
    async def start_job(
        feature: str,
        file: str,
        options: dict[str, Any] | None = None,
        file_2: str | None = None,
    ) -> Any:
        """Upload local file(s) and start a processing job. Returns {job_id, status} at once; then poll job_status.

        `file` is a path on this computer; `file_2` is the second file for two-file features such as
        compare. `options` overrides the account settings for this one call. Size limits come from
        account -> limits: video max_video_mb (100 MB unless the account says otherwise), photo
        max_file_mb (60 MB by default); an oversized file is refused before the upload starts.
        Files are streamed and never load into memory, but uploading a video can take longer than
        60 seconds: a client with a 60 s tool timeout may cut this call while the upload still runs.
        """
        first = _source(file)
        second = _source(file_2) if file_2 else None
        limits = await _limits(client)
        for path in (first, second):
            if path is not None:
                _check_size(path, limits)
        body: dict[str, Any] = {
            "feature": feature,
            "upload_id": (await client.upload_file(first))["upload_id"],
        }
        if second is not None:
            body["upload_id_2"] = (await client.upload_file(second))["upload_id"]
        if options:
            body["options"] = options
        job = await client.request("POST", "/v1/jobs", json_body=body)
        source_dirs[str(job["job_id"])] = first.parent
        return {**job, "feature": feature, "next": POLL_HINT}

    @mcp.tool(structured_output=False)
    @_readable_errors
    async def job_status(job_id: str, output_dir: str | None = None) -> Any:
        """Status of a job: queued, running, done, failed or cancelled, with progress, queue position and ETA.

        Call every 5-10 seconds after start_job. When the job is done, its results are saved to
        output_dir (default: the folder of the file given to start_job) and `files` lists the local
        paths; a repeated call returns the files it saved for this job without downloading them
        again. `report` carries the outcome of compare and verify. Result links expire in 30
        minutes, so keep polling until the job has finished. For unik, `progress` grows as copies
        finish, so with few copies it can stay 0 until done; `eta_seconds` is the estimate.
        """
        job = await client.request("GET", f"/v1/jobs/{quote(job_id, safe='')}")
        if job.get("status") != "done":
            return job
        directory = (
            _resolve(output_dir) if output_dir else source_dirs.get(job_id, Path.cwd())
        )
        saved = saved_paths.setdefault(job_id, {})
        files, errors = [], []
        for index, item in enumerate(job.get("results") or []):
            # Only a file saved by this server for this job is taken as downloaded; any other
            # file of the same name is someone else's and stays untouched.
            path = saved.get(index)
            if path is None or path.parent != directory or not path.is_file():
                try:
                    path = await client.download_result(item, directory)
                except (UnikError, OSError) as exc:
                    errors.append({"name": item.get("name"), "error": str(exc)})
                    continue
                saved[index] = path
            files.append(
                {"name": item.get("name"), "path": str(path), "size": item.get("size")}
            )
        done = {**job, "output_dir": str(directory), "files": files}
        if errors:
            done["download_errors"] = errors
        return done

    @mcp.tool(structured_output=False)
    @_readable_errors
    async def cancel_job(job_id: str) -> Any:
        """Cancel a job that is queued or running."""
        return await client.request("DELETE", f"/v1/jobs/{quote(job_id, safe='')}") or {
            "job_id": job_id,
            "cancelled": True,
        }

    return mcp


def main() -> None:
    """Entry point of `unik-mcp`: the stdio server. A configuration problem ends with a message on stderr."""
    try:
        client = UnikClient.from_env()
    except UnikConfigError as exc:
        print(f"unik-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    create_server(client).run()
