# Commands: the eight tool verbs → CLI

The tool exposes eight verbs. The CLI keeps the full names; the Host maps the
verbs onto them, so a script can use either.

| verb | key params | CLI |
|---|---|---|
| `find` | `query`, `uploader`, `after`, `before`, `covers`, `limit`; `scope:"library"` with optional `start` / `end`; `url` | `discover` / `search` / `resolve` |
| `ingest` | `source`; `video_ids` + `default_selected` + `primary`; `job_id` + `wait_ms` (optional `scope:"transcript"`); `campaign_id` | `ingest` / `shortlist` / `jobs` / `campaign` |
| `outline` | `video_id`, `detail` (`digest` \| `overview` \| `map`), `count`, `max_chars`, `start`, `end` | `digest` / `overview` / `map` |
| `read` | `video_id`, `scope` (`transcript` \| `compare`), `start`, `end`, `max_chars`, `aspects` | `transcript` / `compare` |
| `evidence` | `video_id`, `at` (time or a saved `ev_…` ID), `images`, `max_images`, `ocr_tiles` | `evidence` |
| `frames` | `video_id`, `at` / `start`+`end`, `count`, `fps`, `max`, `mode`, `sheet`, `windows`, `crop`, `scale`; `view:"candidates"` / `"ocr"` | `frames` / `candidates` / `ocr-window` |
| `perceive` | `video_id`, `start`, `end`, `fps`, `max_frames`, `brief` | `perceive` |
| `admin` | `admin_action` (`list` \| `export` \| `ocr-index` \| `account` \| `douyin` \| `doctor`), `video_id`, `format`, `account_action`, `folder_id`, `days`; douyin: `douyin_action`, `douyin_url`, `douyin_urls`, `douyin_tab`, `limit` | `list` / `export` / `ocr-index` / `account` / `douyin` / `doctor` |

## Flags worth remembering

- `at`/`start`/`end`: a bare number is **seconds**; `1234ms` or `HH:MM:SS.mmm`
  is milliseconds. A time at/past the media end is `E_OUT_OF_RANGE`.
- `frames` dense windows are capped at 5 s; `windows:N` needs both edges.
- For brief events at unknown times, use `frames` with `mode:"survey"`,
  `start` and `end` only. Each interval of up to six minutes yields one
  timestamped sheet of up to 60 frames. Follow up at the exact timestamps
  for small text or counts. A sampled sheet can miss an event.
- If a transcript is cut short, pass `next.start` as the next `read` start.
- For a local video and a purely visual question at known times, call
  `ingest` with an absolute `source`, `scope:"visual"` and `at`. This returns
  pictures immediately. Use normal ingest for speech, sound, links or a
  later question that needs a transcript.
- For one video needed now, pass `source` and `wait_ms:90000` together to
  `ingest`. Omit the wait for background work. Use `job_id` to check status
  and `video_id` for content. Never restart a video that is still processing.
- For follow-ups, reuse earlier evidence. Compare disputed moments together.
  Expand the timeline for unresolved event order or occurrence counts.
  If a closer look adds no evidence, state the uncertainty.
- `evidence` defaults to 2 images; `images:0` is text-only.
- `perceive`: `brief` ≈ 340 tokens; a full 2.5 min map ≈ 850; >10 min needs a
  window unless `start`/`end` is explicit.
- `admin account` (Bilibili) and `admin douyin` (Douyin account) are read-only in
  the tool; writes are CLI-only (`--confirm`). `douyin_action` = `me` / `profile` /
  `videos` / `status` / `profiles`; `douyin_tab` = `works` / `likes` / `favorites`.
- `admin douyin` batch (optional): `douyin_action:"profiles"` + 1-10
  `douyin_urls` (profile URLs or sec_uids) reads them in one browser session, one
  page per person, ~12 s each. Results are per input (deduped by sec_uid):
  successes carry profile fields, failures carry `error.code`; one bad identity
  never aborts the batch. All-failed returns `E_DOUYIN_PROFILES` and still lists
  every row. `find` Douyin candidates carry a trusted `profile_url`.
- `export`: `format` = `md` / `html` / `json` / `knowledge`; redacts paths unless
  `--include-paths` (CLI).
