# API Reference — Sublarr

All endpoints use the prefix `/api/v1/`. Authentication is via `X-Api-Key` header or UI session cookie unless noted otherwise.

---

## Auth

| Method | Path | Auth | Rate Limit | Description |
|--------|------|------|------------|-------------|
| GET | `/auth/status` | No | — | Check auth state (configured, enabled, authenticated) |
| POST | `/auth/setup` | No | — | First-run: set password (`action: "set_password"`) or disable auth (`action: "disable"`) |
| POST | `/auth/login` | No | 10/min, 30/hour | Verify password and create session |
| POST | `/auth/logout` | Session | — | Clear session |
| POST | `/auth/change-password` | Session | — | Update password (min 8 chars) |
| POST | `/auth/toggle` | Session or API key | — | Enable/disable UI auth. Enabling needs `new_password`; disabling needs `password` and deletes it |

---

## Library

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/library` | Yes | List all series (Sonarr) and movies (Radarr) with profile assignments and missing counts. Params: `sonarr_instance`, `radarr_instance` (name of a configured instance; unknown or absent = default). Every title carries its `instance` |
| GET | `/library/instances` | Yes | Names of the configured Sonarr/Radarr instances, the default of each and the webhook URL path per instance |
| GET | `/library/series/<series_id>` | Yes | [PLEASE VERIFY] Series detail with episodes |
| GET | `/library/episodes/<ep_id>/subtitles` | Yes | List subtitle sidecar files for one episode |
| GET | `/library/series/<series_id>/subtitles` | Yes | List subtitle sidecars for all episodes in a series |
| DELETE | `/library/subtitles` | Yes | Move one or more sidecar files to trash |
| POST | `/library/series/<series_id>/subtitles/batch-delete` | Yes | Batch-trash by language/format filter |
| GET | `/library/trash` | Yes | List all trash batches |
| POST | `/library/trash/<batch_id>/restore` | Yes | Restore a trash batch |
| DELETE | `/library/trash/<batch_id>` | Yes | Permanently delete a trash batch |

---

## Search

| Method | Path | Auth | Rate Limit | Description |
|--------|------|------|------------|-------------|
| GET | `/search` | Yes | 60/min | Full-text search across series, episodes, and subtitles (FTS5 trigram). Params: `q` (min 2 chars), `limit` (max 50) |
| POST | `/search/rebuild-index` | Yes | 5/min | Rebuild FTS5 search index from current DB state |

---

## Subtitles

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/subtitles/download` | Yes | Download a subtitle file by path (query param `path`) |
| GET | `/series/<series_id>/subtitles/export` | Yes | Export series subtitles as ZIP |
| POST | `/subtitles/export-nfo` | Yes | Export NFO sidecar for a single subtitle (query param `path`) |
| POST | `/series/<series_id>/subtitles/export-nfo` | Yes | Bulk NFO export for all subtitles in a series |

---

## Translation

| Method | Path | Auth | Rate Limit | Description |
|--------|------|------|------------|-------------|
| POST | `/translate` | Yes | 30/min | Start async translation job. Returns job ID |
| POST | `/translate/sync` | Yes | 30/min | Synchronous translation (blocks until complete) |
| GET | `/status/<job_id>` | Yes | — | Get translation job status |
| GET | `/jobs` | Yes | — | List translation jobs |
| POST | `/jobs/<job_id>/retry` | Yes | — | Retry a failed translation job |
| POST | `/translate/batch` | Yes | 5/min | Batch translate multiple files |
| GET | `/translate/batch/status` | Yes | — | Batch translation status |
| POST | `/translate/retranslate/<job_id>` | Yes | — | Re-translate a completed job |
| POST | `/translate/retranslate/batch` | Yes | — | Batch re-translate |
| GET | `/translate/retranslate/status` | Yes | — | Re-translate batch status |
| GET | `/translate/backends` | Yes | — | List available translation backends and status |
| POST | `/translate/backends/test/<name>` | Yes | — | Test a specific backend |
| GET | `/translate/backends/<name>/config` | Yes | — | Get backend config |
| PUT | `/translate/backends/<name>/config` | Yes | — | Update backend config |
| GET | `/translate/backends/templates` | Yes | — | Get backend config templates |
| POST | `/translate/backends/ollama/pull` | Yes | — | Pull an Ollama model |
| GET | `/translate/backends/stats` | Yes | — | Backend performance stats |
| GET | `/translate/translation-memory/stats` | Yes | — | Translation memory cache stats |
| DELETE | `/translate/translation-memory/cache` | Yes | — | Clear translation memory cache |

Note: Translation routes are registered under the `/api/v1/translate` blueprint. [PLEASE VERIFY] exact prefix for nested routes like `/backends` and `/translation-memory`.

---

## Wanted

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/wanted` | Yes | Paginated list of wanted subtitle items. Params: `page`, `per_page`, `type`, `status`, `series_id`, `subtitle_type` |
| POST | `/wanted/batch-search` | Yes | Batch search providers for wanted items. Accepts `item_ids` or `series_ids` |
| POST | `/wanted/batch-translate` | Yes | Batch translate multiple wanted items |

`GET /wanted` also takes `probe_state` (`verified`, `analyzing`, `unanalyzable`, `unclassified`); `GET /wanted/summary` returns `by_probe_state`. A revived item records the providers that revived it (`revive_providers`) and its next search asks only those (setting `wanted_revive_targeted`).

---

## Webhooks

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/webhook/sonarr` | Webhook secret | Sonarr download/upgrade webhook — triggers scan/search/translate pipeline |
| POST | `/webhook/radarr` | Webhook secret | Radarr download/upgrade webhook — triggers scan/search/translate pipeline |
| POST | `/webhook/jellyfin` | Webhook secret | Jellyfin playback-start webhook — triggers subtitle search on play |

Instance: with several Sonarr/Radarr instances the webhook names its instance by `?instance=<name>` or by the `instanceName` of the payload. An unknown name answers 400; no name uses the default instance and logs a warning.

Webhook auth: the caller sends the webhook secret in the `X-Api-Key` header. The secret is generated on first start, shown and regenerated under Settings → System → Hooks (`GET /system/webhook-secret`, `POST /system/webhook-secret/regenerate`), and opens these routes only. The API key is still accepted here while `webhook_legacy_auth` is on (the default); turn it off once every connection uses the webhook secret.

---

## Tools

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/tools/remove-hi` | Yes | Remove hearing-impaired markers from a subtitle file |
| POST | `/tools/adjust-timing` | Yes | Adjust subtitle timing (offset) |
| POST | `/tools/common-fixes` | Yes | Apply common subtitle fixes |
| POST | `/tools/preview` | Yes | Preview subtitle content |
| POST | `/tools/content` | Yes | [PLEASE VERIFY] Get subtitle content |
| POST | `/tools/backup` | Yes | Create subtitle backup |
| POST | `/tools/validate` | Yes | Validate subtitle file |
| POST | `/tools/parse` | Yes | Parse subtitle file |
| POST | `/tools/health-check` | Yes | Subtitle health check |
| POST | `/tools/health-fix` | Yes | Auto-fix subtitle health issues |
| POST | `/tools/auto-sync` | Yes | Sync subtitle timing to video (ffsubsync/alass) |
| POST | `/tools/compare` | Yes | Compare two subtitle files |
| POST | `/tools/diff` | Yes | Compute cue-level diff between two subtitle versions |
| POST | `/tools/diff/apply` | Yes | Apply accepted/rejected diff changes |
| POST | `/tools/remove-credits` | Yes | Detect and remove credit lines |
| POST | `/tools/detect-opening-ending` | Yes | Detect OP/ED regions in subtitle file |
| POST | `/tools/advanced-sync` | Yes | Advanced sync with chapter range support |
| GET | `/tools/quality-trends` | Yes | [PLEASE VERIFY] Subtitle quality trend data |

---

## Config

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/config` | Yes | Get current configuration (secrets masked with `***configured***`) |
| PUT | `/config` | Yes | Update configuration values. Validates enum fields and URL fields (SSRF protection) |
| POST | `/settings/path-mapping/test` | Yes | Test a Sonarr/Radarr path mapping |
| POST | `/config/export` | Yes | [PLEASE VERIFY] Export configuration |
| POST | `/config/import` | Yes | [PLEASE VERIFY] Import configuration |

---

## Quality (AI, advisory)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/quality/ai` | Yes | Stored AI quality verdict for a subtitle sidecar. Param: `path` (absolute sidecar path). `result` is `null` when not analyzed |
| POST | `/quality/ai/analyze` | Yes | Queue background AI quality analysis of a sidecar. Body: `path`, optional `language`. Requires `ai_quality_enabled`; 202 on queue |

History rows (`GET /history`) carry the verdict inline as `ai_quality` (`verdict`, `scores`, `reasons`, `model`, `sampled_cues`, `created_at`) or `null`.

---

## System / Health

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/health` | No | Health check — status, version (auth-gated since 0.31.0), service connectivity |
| GET | `/health/detailed` | Yes | Detailed health with per-service breakdown |
| GET | `/update` | Yes | Check for new version via GitHub releases |
| GET | `/stats` | Yes | System statistics |
| GET | `/statistics` | Yes | Detailed usage statistics |
| GET | `/statistics/export` | Yes | Export statistics as CSV |
| GET | `/logs` | Yes | Recent log entries |
| GET | `/logs/download` | Yes | Download the anonymised support bundle (ZIP). Add `?raw=1` for the plain log file — the pre-1.11.0 behaviour |
| GET | `/logs/rotation` | Yes | Get log rotation config |
| PUT | `/logs/rotation` | Yes | Update log rotation config |
| GET | `/database/health` | Yes | Database health status |
| POST | `/database/backup` | Yes | Create database backup |
| GET | `/database/backups` | Yes | List database backups |
| POST | `/database/restore` | Yes | Restore database from backup |
| POST | `/database/vacuum` | Yes | Run VACUUM on database |
| POST | `/backup/full` | Yes | Full backup (DB + config + subtitles) |
| GET | `/backup/full/download/<filename>` | Yes | Download a full backup file |
| POST | `/backup/full/restore` | Yes | Restore from full backup |
| GET | `/backup/full/list` | Yes | List full backups |
| GET | `/cache/ffprobe/stats` | Yes | ffprobe cache statistics |
| POST | `/cache/ffprobe/cleanup` | Yes | Clean up ffprobe cache |
| GET | `/tasks` | Yes | List background tasks and their state |
| POST | `/tasks/<name>/cancel` | Yes | Cancel a background task |
| POST | `/tasks/cleanup/trigger` | Yes | Trigger cleanup task |
| POST | `/tasks/upgrade-scan/trigger` | Yes | Trigger upgrade scan task |
| POST | `/tasks/cleanup-jobs` | Yes | Clean up old translation jobs |
| GET | `/notifications/test` | Yes | [PLEASE VERIFY] Test notification delivery |
| GET | `/notifications/status` | Yes | Notification system status |
| GET | `/openapi.json` | Yes | OpenAPI spec (auto-generated) |

---

## Metrics

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/metrics` | Yes | Prometheus metrics endpoint. Exposes system (CPU, memory, disk), business (translation counts/duration), queue, database, cache, Redis, HTTP, and circuit breaker metrics |

---

## Media

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/media/stream` | API key required | Stream video file with HTTP 206 range support. Query param: `path`. Requires `streaming_enabled` setting. `is_safe_path()` enforced |
| GET | `/video/embedded-subtitle` | API key required | One text subtitle track inside a video as ASS or SRT text (header `X-Subtitle-Format`), cached per file version. Query params: `file_path`, `sub_index` (the `sub_index` of `/library/episodes/<id>/tracks`). `403` outside the media path, `404` unknown track, `415` picture-based track. |

---

## WebSocket

| Protocol | Path | Auth | Description |
|----------|------|------|-------------|
| Socket.IO (EIO4) | `/socket.io` | API key on connect | Real-time events: translation progress, webhook pipeline status, log messages, task updates. Namespace connect requires valid API key |

---

## Repair, providers and diagnostics (1.23 / 1.24)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/repair/sparse-sidecars` | Yes | Full sidecars of wanted languages with almost no dialogue or cut off before half of the video (`sparse`, `truncated`, `unclear`). Read-only. Param: `language` |
| POST | `/repair/sparse-sidecars/requeue` | Yes | Body `{"paths": [...]}` (the `sidecar` of each finding to take) or `{"confirm_count": n}` for all of them (`n` must be the current number, else 409 with `count`). Moves the sidecars, every format of the language, to the restorable trash and searches again (`unclear` is never requeued) |
| GET | `/repair/language-agreement` | Yes | Last finished result of the audit: sidecars the video's own evidence names as wrong. Each finding has `culprit` (path), `kind` (`wrong_episode_or_content` or `misaligned` with `offset_s`), `evidence` (codes: `embedded_disagrees`, `embedded_own_language_disagrees`, `embedded_offset`, `sidecars_disagree`, `sidecar_offset`, `cues_past_video_end`, `ends_early`, `far_fewer_lines`, `same_dialogue_as_other_episode`) and the side it was compared with. `unclear` counts disagreements nothing could attribute (never listed), `pending` the videos whose embedded tracks are still unread; plus `scanned`, `finished_at` and `job` (progress of a running pass). Never scans |
| POST | `/repair/language-agreement/run` | Yes | Start the audit in the background. Body: `language`, `text_check` (off by default), `max_extracts` (embedded tracks read in this pass). 409 `busy` while one runs; `POST .../cancel` stops it |
| POST | `/repair/language-agreement/requeue` | Yes | Body `{"items": [{"video": ..., "language": ..., "path"?: ..., "mtime_ns"?: ..., "size"?: ...}]}`: trash the named culprit sidecar and search again; only sidecars the evidence still names are accepted, never the reference side. With `path` (a finding's `culprit`, plus its `culprit_mtime_ns` / `culprit_size` as `mtime_ns` / `size`) the item is skipped unless the culprit is still exactly that unchanged file; without it the language resolves to the sidecar the evidence names now |
| GET | `/repair/duplicate-dialogue` | Yes | Last finished result of the audit (episodes of one series whose sidecars hold the same dialogue; `match` exact or near, `similarity`, `ambiguous` (fewer than 60 shared lines: a repeated OP/ED/recap section, never flagged, requeue refuses it), per member `provenance`, `embedded_lift`, `likely_owner`), `scanned`, `finished_at` and `job`. Never scans |
| POST | `/repair/duplicate-dialogue/run` | Yes | Start the audit in the background. Body: `language`, `instance`. 409 `busy` while one runs; `POST .../cancel` stops it |
| POST | `/repair/duplicate-dialogue/requeue` | Yes | Body `{"paths": [...]}` (required, at most 200, else 400): trash the picked sidecars and search again; only files the audit still reports in a group are accepted |
| GET | `/repair/sign-cues` | Yes | Last finished result of the sign-cue scan: plain SRT sidecars whose dialogue is interrupted by sign or on-screen-text cues (short label cues that overlap speech). Each finding has `sidecar`, `video`, `language`, `cues`, `strong`, `confirmed` (cues the fansub's ASS typesets as signs), `possible`, `sha256` (of the file the scan read) and `signs`; each sign has `position`, `start_ms`, `end_ms`, `text`, `confidence` (`strong` = two signals, `possible` = one), `reason` (the signals) and `under` (the speech shown at the same time). Plus `job` for a running pass |
| GET | `/repair/sign-cues/review` | Yes | The last scan as plain text for a person or another AI to check: one block per file, one line per cue with time, confidence, signals, the cue and the speech under it. Query `confidence` (`strong` default, `possible`, `all`), `limit` (files, default 200). Reads only |
| POST | `/repair/sign-cues/run` | Yes | Start the scan in the background (reads only). Body: `language`, `path` (folder or video). 409 `busy` while one runs; `POST .../cancel` stops it |
| POST | `/repair/sign-cues/clean` | Yes | Body `{"items": [{"path", "positions", "sha256"}]}` (1-500, `positions` required): rewrite each SRT without the named cues. A file whose SHA-256 differs from the scan's is skipped (`changed`); only cues still found as signs go. The original is kept (`.sublarr/backups`), verified equal before anything is written. Returns the count per outcome |
| GET | `/repair/audio-cleanup` | Yes | Plan per video for the audio tracks of languages not in `audio_cleanup_keep_languages`. Params: `scope`, `offset`, `limit`. Writes nothing |
| POST | `/repair/audio-cleanup/run` | Yes | Body `scope`, `limit`, `resume`, `dry_run` (default true). A real run needs `audio_cleanup_allow_remove` (else 409) and `"acknowledge_risk": true` (else 409 `risk_ack_required`) |
| GET | `/repair/audio-cleanup/status` | Yes | Progress of the running or last run |
| POST | `/repair/audio-cleanup/cancel` | Yes | Stop after the current video |
| GET | `/automation/examples` | Yes | Params `kind` (a setting from the risk list below, else 400), `limit` (max 3). Up to 3 real before/after examples from the user's own sidecars, computed in dry mode (nothing is written; at most 200 files, about 2 s, cached 60 s). Returns `{"examples": [{"label", "before", "after"}], "scanned": n}`; empty when nothing would change or the setting has no preview |
| GET | `/providers/leaderboard` | Yes | Providers ranked by the downloads that are still the newest subtitle of their video. Param: `days` (default 90) |
| GET | `/path-mapping/suggest` | Yes | `remote=local` path-mapping suggestions from the media servers' library folders. Read-only |
| GET | `/usage-stats/last-payload` | Yes | Consent, install ID and the exact payload that was last sent |
| GET | `/health` | Yes | The `database` block holds the start-up checks: `quick_check`, `persistent_volume`, `needs_attention` |
| POST | `/database/backup` | Yes | Create a database backup now (also behind the banner's "Back up now") |

### Risk acknowledgement

> USE AT YOUR OWN RISK. Settings and actions that change or delete library data (subtitle files, video containers, audio and subtitle tracks) need an explicit acknowledgement from the owner. Removed data is only kept as a backup until the trash retention runs out. An AI agent or script must show the owner real examples (`GET /automation/examples?kind=<setting>`) and get a confirmation before it sends `"acknowledge_risk": true`.

Without the flag the server answers **409** and changes nothing:

```json
{"code": "risk_ack_required", "setting": "auto_process_hi_removal",
 "warning": "USE AT YOUR OWN RISK. ...", "changes": "...", "retention": "...",
 "examples_url": "/api/v1/automation/examples?kind=auto_process_hi_removal"}
```

- `PUT /config` and `POST /config/import`: a registered setting that goes from off to on (for `cleanup_signs_removal_level`: from `off` to any other level) needs `acknowledge_risk: true` in the body. Turning off, or saving a value that stays on, never asks. The flag is not stored.
- `POST /repair/audio-cleanup/run` and `POST /repair/stream-sweep/run` with `remove: true`: a real run (`dry_run: false`) needs the flag. Dry runs and extract-only runs never ask.
- `POST /repair/sign-cues/clean`: always needs the flag (it rewrites subtitle files).
- Registered settings (`services/risk_gate.py`, kept equal to the UI list by a test): `embedded_sweep_allow_remove`, `audio_cleanup_allow_remove`, `embedded_extract_remove_from_container`, `cleanup_foreign_tracks_default`, `foreign_track_sweep_enabled`, `auto_cleanup_after_extract`, `auto_process_hi_removal`, `auto_process_credit_removal`, `auto_process_common_fixes`, `upgrade_quarantine_sidecars`, `sign_cue_auto_clean`, `cleanup_signs_removal_level`, `auto_repair_enabled`, `subtitle_health_auto_fix`, `auto_sync_after_download`.

Audit-style `GET`s read the sidecars and cached video lengths and change nothing; the `POST .../requeue` routes move files to the subtitle trash (restorable under Library → Trash).

---

## Additional Route Groups

These routes exist but are not documented in detail here. See the corresponding route files for specifics.

| Route file | Prefix | Purpose |
|------------|--------|---------|
| `providers.py` | `/providers` | Subtitle provider management, stats, search |
| `profiles.py` | `/profiles` | Language profile CRUD |
| `languages.py` | `/languages` | Available language list |
| `plugins.py` | `/plugins` | Plugin management |
| `marketplace.py` | `/marketplace` | Plugin marketplace (GitHub discovery, install, uninstall) |
| `glossary` (in library.py) | `/glossary` | Glossary term CRUD, suggest, export |
| `api_keys.py` | `/api-keys` | Service API key management, import/export |
| `standalone.py` | `/standalone` | Standalone mode scanner and library |
| `whisper.py` | `/whisper` | Whisper transcription endpoints |
| `video_sync.py` | `/video-sync` | Video-based subtitle sync |
| `audio.py` | `/audio` | Audio waveform and extraction |
| `ocr.py` | `/ocr` | OCR subtitle extraction |
| `hooks.py` | `/hooks` | Lifecycle hook management |
| `blacklist.py` | `/blacklist` | Provider result blacklist |
| `filter_presets.py` | `/filter-presets` | Saved filter preset CRUD |
| `fansub_prefs.py` | `/fansub-prefs` | Per-series fansub group preferences |
| `anidb_mapping.py` | `/anidb` | AniDB-TVDB mapping management |
| `tracks.py` | `/tracks` | [PLEASE VERIFY] Media track info |
| `remux.py` | `/remux` | [PLEASE VERIFY] Remux operations |
| `nfo.py` | `/nfo` | NFO metadata endpoints |
| `mediaservers.py` | `/mediaservers` | Media server (Jellyfin/Emby) management |
| `integrations.py` | `/integrations` | External integration management |
| `notifications_mgmt.py` | `/notifications` | Notification channel management |
| `spell.py` | `/spell` | Spell checking |
| `cleanup.py` | `/cleanup` | [PLEASE VERIFY] Cleanup operations |
| `video.py` | `/video` | [PLEASE VERIFY] Video file operations |
| `series_audio.py` | `/series-audio` | Per-series audio track preferences |
