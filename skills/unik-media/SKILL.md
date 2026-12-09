---
name: unik-media
description: Process photos and videos with the Unik media API. Use when the user asks to strip or clean metadata from a photo or video (EXIF, GPS, camera and device data), apply or pick a device profile, make unique copies of a video (unik), or compare or verify media files.
---

# Unik media

Cleaning and reworking of media files on the Unik server: metadata, device profiles, unique video copies, file comparison. Everything runs through the `unik` MCP server, so the API key never enters the conversation.

## Before the first call

- The `unik` MCP server must be connected. If its tools are missing, stop and point the user to the repository README (connection for Claude Code, Claude Desktop, claude.ai, Cursor, VS Code, Codex, OpenCode).
- Never print, repeat or save the API key. It lives only in the MCP server settings. If the user pastes it into the chat, do not echo it back.
- One job runs per account at a time.

## Steps

1. **Account.** Call `account`. It shows the subscription, free tries left, Unik access, balance and `limits`. Without access to a paid feature the API answers 402: report it, do not retry.
2. **Feature.** Call `list_features`. It is the only source of valid feature keys and option names. What each feature does: `references/features.md`.
   - For `unik`, when the user says how the copies should look (gentle, close to the original, for TikTok, Reels or Shorts), call `list_unik_presets` and pick the preset by its `title`, `summary` and `note`. Finer changes go into the `settings` option by the keys of `schema`.
3. **Start.** Call `start_job(feature, file, options?, file_2?)`.
   - Local server: `file` is a path on the user's computer. The server checks the size limits and uploads the file itself.
   - Remote server: `file` is an `upload_id`. Get it first: call `create_upload_url`, then upload from the terminal with the script of this skill (`scripts/upload.py`):

     ```bash
     python3 scripts/upload.py "<file>" "<url>" '<headers>'
     ```

     `url` and `headers` come from `create_upload_url`. The script prints `{"upload_id": ..., "kind": ..., "size": ...}`. If Python cannot verify the server certificate, the script retries through `curl` by itself. Never switch certificate checks off.
   - Uploading a video may take longer than 60 seconds, and some clients cut a tool call at 60 seconds. Say so before starting a file near the size limit.
4. **Poll.** Call `job_status(job_id)` every 5–10 seconds until `status` is `done`, `failed` or `cancelled`. Do not stop at the first `queued` or `running`. For `unik`, `progress` grows as copies finish: with one or two copies it stays 0 until the end, `eta_seconds` tells how long to wait.
5. **Result.** On `done` the local server has already saved the results to `output_dir` (default: the folder of the source file) and lists them in `files`: give the user these paths. The remote server returns `results` with links valid for 30 minutes: give the links at once. For `compare` and `verify` the outcome is in `report`. On `failed` show `error`.

## Which server is connected

| | Local `unik` (package `unik-mcp`) | Remote `unik` (`…/mcp`) |
|---|---|---|
| `create_upload_url` tool | absent | present |
| `file` in `start_job` | path on disk | `upload_id` |
| Who uploads | the server | the agent, with `scripts/upload.py` |
| Results on `done` | saved to disk, `files` lists paths | `results` lists links for 30 minutes |

## Errors

| Answer | What to do |
|---|---|
| 401 `unauthorized` | The key is wrong or revoked. The user issues a new one in the bot. Do not retry. |
| 402 `payment_required` | No access to the feature (subscription, Unik access or balance). Show `detail`. Do not retry. |
| 403 | The user is blocked in the bot. |
| 404 | Unknown `job_id` or a job of another account. |
| 409 `busy` | A job is already running. Poll it with its `job_id` or cancel it with `cancel_job`, then start again. |
| 413 | The file is too large: see the limits. |
| 415 | The file type is not supported. |
| 429 | Too many requests. Wait the `Retry-After` seconds, then repeat. |
| Timeout or network error | Wait a few seconds and repeat once. |

## Limits

- One job at a time per account.
- Video up to 100 MB, photo up to 60 MB by default. The current values are in `account` → `limits`: `max_video_mb`, `max_file_mb`.
- Video length: `limits.video_max_seconds`; for `unik` copies `limits.unik_max_seconds`.
- 30 uploads per hour, 120 requests per minute.
- An upload lives 1 hour, a result link 30 minutes.

## Account settings

Change them only when the user asks: `list_profiles` and `set_active_profile` for the device profile, `get_settings` and `update_settings` for the processing toggles, `search_city` for the geo point.

Updated: 2026-12-09
