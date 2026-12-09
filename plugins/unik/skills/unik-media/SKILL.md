---
name: unik-media
description: Process photos and videos with the Unik media API. Use when the user asks to strip or clean metadata from a photo or video (EXIF, GPS, camera and device data), apply or pick a device profile, make unique copies of a video (unik), or compare or verify media files.
---

# Unik media

Cleaning and reworking of media files on the Unik server: everything runs through the `unik` MCP server, so the API key never enters the conversation.

## Before the first call

- The `unik` MCP server must be connected. If its tools are missing, stop and point the user to the repository README (connection for Claude Code, Claude Desktop, claude.ai, Cursor, VS Code, Codex, OpenCode).
- Never print, repeat or save the API key. It lives only in the MCP server settings. If the user pastes it into the chat, do not echo it back.
- One job runs per account at a time.
- Call `account` (subscription, balance, limits) before paid work, so that a 402 refusal does not come after the file is uploaded.

## The server is the source of truth

Features, options, presets and limits change, so this skill does not list them. First of all call `list_features`, and take feature keys and option names only from its answer. Call `list_unik_presets` only when the job is `unik`, and take presets only from its answer. The limits of the account are in `account` → `limits`. Never invent an option or a preset, and never take one from memory.

## Steps

1. **Upload.** Which server is connected decides who uploads the file:
   - Local server: nothing to upload. `file` in `start_job` is a path on the user's computer; the server checks the size limits and uploads the file itself.
   - Remote server (the tool `create_upload_url` is present): `file` is an `upload_id`. Call `create_upload_url`, then upload from the terminal with the script of this skill (`scripts/upload.py`):

     ```bash
     python3 scripts/upload.py "<file>" "<url>" '<headers>'
     ```

     `url` and `headers` come from `create_upload_url`. The script prints `{"upload_id": ..., "kind": ..., "size": ...}`. If Python cannot verify the server certificate, the script retries through `curl` by itself. Never switch certificate checks off.

   Uploading a video can take longer than 60 seconds, and some clients cut a tool call at 60 seconds; with the local server the long call is `start_job`. Say so before starting a file near the size limit.
2. **Start.** Call `start_job(feature, file, options?, file_2?)` with a `feature` key from `list_features`; `options` holds only the keys to change for this one job. The `default` of a `unik` option is the setting the user saved before, not a neutral value. For `unik`, a look named in words ("gentle", "for TikTok") is a preset: match the words to `title`, `summary` and `note` in `list_unik_presets` and pass its `name` as `preset`; finer changes go into the `settings` option by the keys of its `schema`.
3. **Poll.** Call `job_status(job_id)` every 5–10 seconds until `status` is `done`, `failed` or `cancelled`. Do not stop at the first `queued` or `running`.
4. **Result.** Local server: on `done` the results are already saved to `output_dir` (default: the folder of the source file) and listed in `files`: give the user these paths. Remote server: `results` holds links valid for 30 minutes, give them at once. For `compare` and `verify` the outcome is in `report`. On `failed` show `error`.

## Plugin update

If `account` or `list_features` returns `plugin_update`, the local server is older than the Unik server expects. Show the text to the user as it is.

## Errors

| Answer | What to do |
|---|---|
| 401 `unauthorized` | The key is wrong or revoked. The user issues a new one in the bot. Do not retry. |
| 402 `payment_required` | No access to the feature (subscription, Unik access or balance). Show `detail`. Do not retry. |
| 403 | The user is blocked in the bot. |
| 404 | Unknown `job_id` or a job of another account. |
| 409 `busy` | A job is already running. Poll it with its `job_id` or cancel it with `cancel_job`, then start again. |
| 413 | The file is too large: see `account` → `limits`. |
| 415 | The file type is not supported. |
| 429 | Too many requests. Wait the `Retry-After` seconds, then repeat. |
| Timeout or network error | Wait a few seconds and repeat once. |

## Account settings

Change them only when the user asks: `list_profiles` and `set_active_profile` for the device profile, `get_settings` and `update_settings` for the processing toggles, `search_city` for the geo point.

Updated: 2026-12-09
