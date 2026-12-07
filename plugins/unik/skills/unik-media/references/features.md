# Features and options

The keys below are the base list of the API contract. `list_features` returns the live set with every option's `type`, `enum` and `default`; where the two differ, `list_features` wins. Never invent an option name.

## Keys

| Key | Input | Payment | Result |
|---|---|---|---|
| `clean` | one photo or video | subscription or a free try | cleaned file in `results` |
| `unik` | one photo or video | Unik access | copies in `results` |
| `synthid_remove` | see `list_features` | balance, `price_cents` per job | file in `results` |
| `compare` | two files (`file`, `file_2`) | see `list_features` | comparison in `report` |
| `verify` | one file | see `list_features` | check in `report` |

## Options

`options` in `start_job` holds only the keys to change for this one job.

### `clean`

Options override the account settings for one call. The names are the `options` keys that `list_features` shows for `clean`; without `options` the account settings apply (`get_settings`). A lasting change goes through `update_settings`.

The active device profile (`list_profiles`, `set_active_profile`) and the geo point apply as well.

### `unik`

Options are the fields of the Unik service job; `list_features` shows which of them are open.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `copies` | integer 1–500 | 1 | number of copies; the service may cut it to the preset ceiling |
| `mode` | 1 or 2 | 1 | 1: full-length copies; 2: 18-second mixes of 2-second pieces |
| `music` | boolean | false | replace the sound with a random track |
| `subtitles` | boolean | false | automatic subtitles from speech |
| `overlays` | boolean | false | random visual effect |
| `flip` | boolean | false | turn the video upside down |
| `compress` | boolean | false | squeeze harder |
| `strong` | boolean | false | photo: change the frame more |
| `mirror` | boolean | false | photo: allow mirrored copies |

Video-only options apply to video, photo-only to photo.

### `synthid_remove`, `compare`, `verify`

No options unless `list_features` lists them. `compare` takes the second file in `file_2`.

## File types and limits

- Photos: JPEG, PNG and other formats Pillow opens. HEIC is not supported.
- Video containers: MP4 and MOV, MKV, AVI, MPEG-TS, MPEG, FLV, WMV and ASF, OGG.
- Size: video up to 100 MB, photo up to 60 MB by default; the exact values are in `account` → `limits` (`max_video_mb`, `max_file_mb`).
- Length: `limits.video_max_seconds`; for `unik` copies `limits.unik_max_seconds`.

Updated: 2026-12-06
