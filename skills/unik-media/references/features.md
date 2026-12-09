# Features and options

The keys below are the base list of the API contract. `list_features` returns the live set with every option's `type`, `enum` and `default`; where the two differ, `list_features` wins. Never invent an option name.

## Keys

| Key | Input | Payment | Result |
|---|---|---|---|
| `clean` | one photo or video | subscription or a free try | cleaned file in `results` |
| `unik` | one photo or video | Unik access | copies in `results` |
| `compare` | two files (`file`, `file_2`) | see `list_features` | comparison in `report` |
| `verify` | one file | see `list_features` | check in `report` |

## Options

`options` in `start_job` holds only the keys to change for this one job.

### `clean`

Options override the account settings for one call. The names are the `options` keys that `list_features` shows for `clean`; without `options` the account settings apply (`get_settings`). A lasting change goes through `update_settings`.

The active device profile (`list_profiles`, `set_active_profile`) and the geo point apply as well.

### `unik`

The `default` of each option in `list_features` is the user's own saved setting from the bot panel, not a neutral value: an option left out of `options` takes it. Pass every option that matters for this job explicitly.

How video copies differ from the original is set by `preset` and `settings`:

- `preset`: call `list_unik_presets`. Each preset has `name` (the value to pass), `title`, `summary`, `note` and the `settings` it changes. Match the user's words to `title` and `summary`: "gentle" or "close to the original" is `gentle`, a platform is `tiktok`, `instagram_reels`, `youtube_shorts` or `facebook_reels`, nothing named is `auto`. `note` states the preset's own limits, such as how many distinguishable copies it gives: keep `copies` within them.
- `settings`: changes on top of the preset as `{section: {param: value}}`. Sections and params are in `schema.sections` of `list_unik_presets`, with `type`, `min`, `max`, `default` and `hint`. A `range` param takes a pair `[from, to]`. Pass only the params to change.

The other options switch job extras on and off:

| Option | Type | Meaning |
|---|---|---|
| `copies` | integer 1–`limits.max_copies` | number of video copies |
| `photo_copies` | integer 1–`limits.max_copies` | number of photo copies |
| `music` | boolean | add a track |
| `music_background` | boolean | keep the track quiet under the voice |
| `noises` | boolean | background noise; volume `noise_volume`, 1–100 % |
| `bw` | boolean | black and white |
| `flip` | boolean | turn the video upside down |
| `compress` | boolean | squeeze harder |
| `mix` | boolean | 18-second mixes of 2-second pieces instead of full-length copies |
| `trim_start`, `trim_end` | number 0–600 | seconds cut from the start and the end |
| `out_name` | string up to 60 | name of the copies: `name_1`, `name_2`; `-` keeps the source name |
| `watermark_text` | string up to 40 | text plate; `-` turns it off |
| `watermark_at`, `watermark_duration` | number 0–600 | when the plate appears and for how long, 0 means to the end |
| `watermark_position` | enum | where the plate sits; `list_features` lists the values |
| `strong` | boolean | photo: change the frame more |
| `mirror` | boolean | photo: allow mirrored copies |

Video-only options apply to video, photo-only to photo.

### `compare`, `verify`

No options unless `list_features` lists them. `compare` takes the second file in `file_2`.

## File types and limits

- Photos: JPEG, PNG and other formats Pillow opens. HEIC is not supported.
- Video containers: MP4 and MOV, MKV, AVI, MPEG-TS, MPEG, FLV, WMV and ASF, OGG.
- Size: video up to 100 MB, photo up to 60 MB by default; the exact values are in `account` → `limits` (`max_video_mb`, `max_file_mb`).
- Length: `limits.video_max_seconds`; for `unik` copies `limits.unik_max_seconds`.

Updated: 2026-12-09
