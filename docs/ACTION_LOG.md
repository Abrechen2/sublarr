# Action log

Sublarr records everything it does to the library, automatic or manual, in
one table: `activity_log`. Activity → History reads it, the statistics will
count from it, and each row can say how to revert it. This note is the
contract for code that writes rows, reverts them and keeps versioned backups.

## Schema (`backend/db/models/activity.py`, migration `al1_action_log`)

| Column | Meaning |
|---|---|
| `id`, `created_at` | Row id; when it was recorded (UTC). |
| `event_type` | Coarse legacy group (`download`, `translate`, `extract`, `delete`, `scan`, `search`, `cleanup`, `sync`, `repair`, `other`). Kept so `?type=` and old readers keep working. |
| `action` | Fine-grained name from the list below. |
| `status` | `success`, `failed`, `warning` (partial), `pending` (a `sidecar_move` whose file has not moved yet, see Undo contract), legacy `rollback`. |
| `triggered_by` | `schedule`, `manual`, `webhook`, `automation`; NULL = unknown (rows from before the migration). |
| `job_id`, `job_run_id` | Scheduler job (JobSpec id) that ran it; `job_run_id` is the `scheduler_job_runs` row, filled in when the run's row is written at its end (`services/scheduler/ticks.py::_link_action_log`). No FK. |
| `series_id`, `episode_id`, `movie_id` | Sonarr/Radarr ids, as in `wanted_items`. |
| `standalone_series_id`, `standalone_movie_id` | Standalone ids. |
| `instance_name` | Arr instance of the ids (ids repeat across instances). |
| `subject_title` | Series or movie title shown in the UI ("Hell's Paradise"). |
| `file_path` | The file acted on. |
| `language` | Subtitle language code, if one. |
| `summary_key`, `params_json` | The UI renders `history.summary.<summary_key>` with `params` (i18n DE/EN). Defaults to the action. `params.season_episode` overrides the episode label taken from the path. |
| `details_json` | Free-form technical detail, shown when a row is expanded. |
| `undo_kind`, `undo_ref`, `undo_expires_at`, `undone_at` | Undo contract, below. |

Indexes: `(created_at)`, `(action, created_at)`, `(series_id)`.
Retention: `activity_log_retention_days` (default 365, 0 = keep forever),
purged daily at 03:35 by the `activity_log_cleanup` job in batches of 5000.

## Actions

Each action belongs to exactly one group; a group is a filter chip in the
history view. Source of truth: `ACTION_GROUPS` in
`backend/services/action_log.py`.

| Group | Actions |
|---|---|
| download | `downloaded`, `upgraded`, `uploaded`, `combined`, `transcribed`, `mt_approved`, `rolled_back` |
| translation | `translated`, `retranslated` |
| extraction | `extracted` |
| cleanup | `hi_removed`, `credits_removed`, `common_fixes_applied`, `signs_cleaned`, `stream_swept`, `audio_cleaned`, `track_stripped`, `foreign_tracks_stripped`, `duplicates_removed`, `orphans_removed`, `cleanup_rule_applied` |
| delete | `trashed`, `deleted` (permanent), `trash_purged`, `backups_pruned` |
| scan | `scanned`, `searched`, `health_scanned` |
| sync | `synced` |
| repair | `repaired`, `health_fixed`, `requeued`, `edited`, `timing_adjusted`, `converted`, `default_track_set`, `sidecar_moved` |
| other | `trash_restored`, `remux_restored`, `nfo_exported`, `undone`, `other` |

A new action: add it to one group, add `history.summary.<action>` (DE and EN)
in `frontend/src/i18n/locales/*/activity.json`, and list it here. An unknown
name is still recorded (with a warning) and lands in "other".

## Writing a row

```python
from services.action_log import record_action

record_action(
    "hi_removed",
    file_path=sidecar_path,          # enough to resolve title and ids
    language="de",
    params={"removed": 14},          # values for the summary text
    trigger="manual",                # optional, see below
    undo_kind="sub_bak",
    undo_ref=backup_path,
    undo_expires_at=now + timedelta(days=settings.subtitle_bak_retention_days),
)
```

- Call it after the change succeeded (or with `status="failed"` and the error
  in `details`).
- **It never raises.** A failure is logged as a warning with its cause and the
  call returns None; the id of the row otherwise.
- **Subject.** Pass what you know. Missing ids and the title are resolved
  from `wanted_items` (the video path itself, else any item in the same
  folder), then from the ids (`standalone_series`, `standalone_movies`,
  `wanted_items`), then from the folder name (skipping `Season NN`).
- **Trigger.** Inferred when not passed: inside a scheduled run →
  `schedule` (and `job_id` is set); inside a request → `manual`, or
  `webhook` under `/webhook/`. Work handed to a background thread loses that
  context, so pass `trigger=` there (`automation` for the automation drain),
  or wrap the thread's work in `with action_trigger("manual"):` (same
  module) so every row written inside it carries that trigger.
- `db.activity.log_activity(event_type, ...)` remains as a wrapper for old
  writers; it maps the old event type to an action.

## Writers and volume

Every library-changing path records at the one place where the effect
happens. Rules that keep the log small:

- **One row per file only where the file itself changed and has its own
  undo**: tool and editor saves, the processor (one row per file, never per
  cue), syncs, translations, downloads, repairs, health fixes, sign-cue
  cleaning, container rewrites (strip, stream sweep, audio cleanup, foreign
  tracks, one row per video).
- **One summary row per run** for everything that works on many files:
  cleanup runs (`log_cleanup`), backup and trash purges, bulk and Wanted
  sidecar deletes, audit requeues and quarantines (one per trash batch),
  the non-target sweep, health-sweep ticks, search and scan runs. Counts go
  to `params.count`; at most 50 paths go to `details.paths`.
- No row for a dry run, a rejected/failed attempt that changed nothing, or a
  run that removed nothing.

| Path | Where it records | Undo today |
|---|---|---|
| Editor, tools (`routes/tools/*`) | each route after the write | `sub_bak` (tool `.bak`) |
| Processor (HI/credits/common fixes) | `subtitle_processor.apply_mods` | `sub_bak` |
| Sync (all engines) | `services/sync_engines/events.write_sync_job_run` (ok only) | `sub_bak` |
| Translation / retranslation | `translator/action_record.py` (translate_file + direct flows) | none (new file) |
| Download, upload, Whisper, combine, upgrade | `db/providers.record_subtitle_download` | `sub_bak` for upgrades |
| Remux strip / default track / restore / delete backup | `routes/remux.py` | `remux_bak` for strips |
| Track extraction (single, series batch) | `routes/tracks.py` | `remux_bak` for the strip |
| Trash: delete, bulk delete, restore, purge, auto-purge | `routes/subtitles/*`, `services/wanted_sidecar_cleanup.py` | `trash_batch` |
| Audit requeues, webhook upgrade quarantine | `services/sidecar_trash.trash_batch(log_action=…)` | `trash_batch` |
| Suspect-sidecar quarantine | `services/suspect_sidecars._trash` | `trash_batch` |
| Wrong-episode move into the empty episode | `services/sidecar_move.move_wrong_sidecar` | `sidecar_move` |
| Cleanup runs | `db/repositories/cleanup.log_cleanup` | none (mixed mechanisms) |
| Backup purges | `remux/backup_cleanup.py`, `services/subtitle_backups.py` | none |
| Health fixes / sweep | `services/subtitle_health/store.record_fix`, `sweep.py` | `health_fix` if reversible |
| Repair, sign cues | `services/repair/runner.py`, `services/srt_sign_audit.py` | none / `sub_bak` |
| Stream sweep, audio cleanup, foreign tracks | `services/embedded_sweep.py`, `audio_cleanup.py`, `foreign_tracks/sweep.py` | `remux_bak` |

`submit_background` carries the submitter's trigger into the task, so
manual background work records `manual`.

## Undo contract

`undo_kind` names the mechanism package D dispatches on; `undo_ref` holds
what that mechanism needs. Set `undo_expires_at` to the time the backing
copy is purged, so the UI can say "undo possible until …". After a revert,
set `undone_at` and record a separate `undone` row referencing the original
id in `params.action_id`.

| `undo_kind` | `undo_ref` | Reverted by |
|---|---|---|
| `trash_batch` | Trash batch id (`<batch_id>`, manifest in the trash folder) | Trash restore |
| `sub_bak` | Absolute path of the subtitle backup (`.sublarr/backups/…`) | `restore_from_bak` |
| `remux_bak` | Absolute path of the container backup | Remux restore |
| `health_fix` | `subtitle_health_fixes.id` | Health-fix rollback |
| `sidecar_move` | Original path of a sidecar the wrong-episode audit moved into the episode its release names (`file_path` is where it is now) | Moves it back; refuses with `changed_since`, `target_missing`, `video_missing` or `target_occupied` |
| `db` | JSON `{"table": …, "id": …, "column": …, "old": …, "new": …}` for a DB-only change (`new` optional) | DB revert |

No `undo_kind` (NULL) means nothing to undo. An unknown kind is dropped with
a warning, the row is still written.

- **File identity.** For `sub_bak`, `remux_bak`, `health_fix` and `sidecar_move`,
  call `record_action` after writing the file. Pass its path as `file_path`.
  The UI hides the resulting `details._undo_target`. For subtitles this includes
  a fresh SHA-256 digest, size and modification time. Video checks use device,
  inode, size, timestamps and samples of the beginning, middle and end.
  The two backup kinds also record the identity of `undo_ref`.
- **Order of a `sidecar_move`.** The row is written as `pending` before the file
  moves and becomes `success` afterwards. `settle_pending_moves`
  (`services/sidecar_move.py`) settles a row a crash left behind: the file
  arrived, the row stays and can be undone; it did not, the row goes.
- **`db` reverts** write only the columns listed in `DB_REVERTIBLE`
  (`services/action_undo_kinds.py`; today `wanted_items.status`). Add a
  column there when a writer needs it. With `new`, the revert refuses when
  the current value is no longer `new`.

## Undo (`POST /api/v1/activity/<id>/undo`)

`services/action_undo.py` dispatches on `undo_kind` to the existing restore
code; `services/action_undo_kinds.py` holds the per-kind checks.

- **Refusals** answer `{error, code}` and change nothing: `not_found` (404),
  `not_undoable`, `already_undone`, `undo_in_progress`, `invalid_ref`,
  `changed_since`, `target_occupied`, `video_missing`, `busy` (409), `expired`,
  `backup_missing`, `target_missing` (410), `restore_failed` (500).
- **Changed since.** Undo checks both the current file and the backup when
  restoring a replacement. Size and mtime alone are insufficient, including
  on older entries. Older remux backups without recorded revisions require
  manual recovery. Health fixes check the stored content hashes when present.
  Trash restores and fixes that removed a file require the original path to
  be free. A move back also checks for another subtitle in the same language.
- **Interrupted undo.** When exactly the recorded bytes are back in place
  already, an undo that died before it was recorded finishes as a success.
- **All or nothing.** A trash batch is restored whole or not at all.
- **Video restores** (`remux_bak`, a `remux_track` health fix) run in the
  background under the media IO gate: 202 `{status: "running", handle}`,
  `GET /system/running` lists `action_undo`, and
  `GET /activity/undo/jobs/<handle>` reports `running`, `done` (with the
  entry) or `failed` (with `code`). The run checks everything again first.
- **Success:** the entry gets `undone_at` and a new `undone` entry with
  `params.action_id`. A second call answers `already_undone`.
- `GET /activity/<id>/undo` answers `{available, code?, message?,
  background?, estimate_minutes?}` without changing anything (the confirm
  panel's duration for a video).

## API

`GET /api/v1/activity` — newest first. Query: `page`, `per_page` (≤ 200),
`group` and `action` (comma lists), `series_id`, `movie_id`,
`standalone_series_id`, `instance_name`, `trigger` (comma list), `status`, `since`,
`until` (ISO 8601), `q` (text in title or path), legacy `type`. Invalid
values answer 400. Response: `{data, page, per_page, total, total_pages}`;
each item carries the columns above plus `group`, `episode_label`, parsed
`params`/`details` and `undo: {kind, ref, expires_at, undone_at, expired,
available} | null`.

`GET /api/v1/activity/facets` — `{all_groups, groups, actions, triggers,
series}` with counts, for the filter controls.

## Statistics

`GET /api/v1/statistics/activity?range=` counts the log per group, action,
trigger (`unknown` when NULL) and scheduler job, with a daily series per
group (`services/statistics_activity.py`). A row without `action` is counted
by its legacy mapping; when that gives nothing it keeps its old `event_type`
with `legacy: true`, in that group if it names one, else in `other`.

`GET /api/v1/statistics/jobs?range=` summarises `scheduler_job_runs` per job.
A job function may return an int or a dict of counts; the tick wrapper keeps
the numeric part in `scheduler_job_runs.result_json` (migration
`sj1_job_run_result`, `services/scheduler/results.py`). `result_totals` sums
the counts of successful runs except state keys (`total`, `total_wanted`,
durations); `last_result` is the newest successful run's result.

## Moving, removing and replacing files

`utils/atomic_write.py` acts only on the bytes that were checked: it renames the
file to a hidden name in the same folder (`.sublarr_parked_…`), verifies that
copy, creates the target exclusively and only then drops the parked file. It
needs no hardlinks. A note in `<config_dir>/moves` is written before the rename;
`recover_interrupted_moves` finishes the move or takes it back at app start,
before the next move, before an undo and when the trash is listed.

Use these helpers instead of checking a path and then calling `os.replace` or
`os.remove` on it. Writers pass the digest of the state they backed up
(`expected_sha256`), so a file changed in between is left alone.

## Versioned backups and the trash

**Subtitle versions** (`services/subtitle_versions.py`). The single-slot
`.sublarr/backups/<name>.bak.<ext>` keeps the state before Sublarr first
changed a sidecar and is never rewritten. Every later change keeps the state
right before it as a version:
`.sublarr/backups/versions/<name stem>.v<YYYYmmddTHHMMSSffffff>.bak.<ext>`.
The newest `MAX_SUBTITLE_VERSIONS` (3) per sidecar are kept; the oldest is
removed once the change that added a fourth is recorded, so an undo of an older row can answer `backup_missing`.

- A writer calls `backup_before_change(path)` **before** it writes and passes
  the returned path as `undo_ref` (`sub_bak_undo(path)` builds the
  `record_action` arguments, expiry counted from the version's stamp). It is
  the single slot on the first change, a version afterwards. It raises
  `OSError` (free space below 64 MiB after the copy, write failure); the
  writer must then leave the file alone. `create_or_get_bak` and
  `backup_before_replace` (sync, downloads) keep a version too, best effort.
- A version keeps the mtime of the state it holds. Undoing the newest row
  restores its version and keeps the current state as a new version first;
  the restored file then matches the previous row's fingerprint, so that row
  can be undone next. An older row refuses with `changed_since` while a newer
  change stands.
- Retention: `subtitle_bak_retention_days`, counted from the stamp. Rows with
  a single-slot or legacy sibling `.bak` ref keep working (swap restore).

**Listed before it moves.** The first file of a batch is written to
`manifest.json`, every further one appended to `planned.jsonl`, each before the
file moves. Closing the batch writes one complete manifest. `read_manifest`
merges both, so a crash leaves a file in place or listed and restorable.

**Trash instead of delete** (`services/trash_actions.py`). These paths move
files into one restorable trash batch per run (`subtitle_trash_retention_days`)
and record one row with `undo_kind = trash_batch`:

| Path | Row |
|---|---|
| Duplicates (`POST /cleanup/duplicates/delete`) | `duplicates_removed` |
| Cleanup rules language filter, format upgrade, orphan files (manual and scheduled) | `cleanup_rule_applied` |
| Orphan delete (`POST /cleanup/orphaned/delete`) | `orphans_removed` |
| Old target of a retranslation (single, batch, wanted item) | `trashed` (`retranslate_replaced`) |
| Subtitles replaced by a manual upload, every spelling of the language | `trashed` (`upload_replaced`) |

A file the batch cannot keep (outside the primary media folder, not a
subtitle, no room for a copy to another drive) stays where it is: a
retranslation is then refused (409) instead of overwriting it; a cleanup rule
falls back to the flat `.sublarr/trash/` as before (counted in
`params.not_restorable`, not part of the undo). Undoing a
`retranslate_replaced` or `upload_replaced` row refuses with `target_occupied` while the new
subtitle is in place; nothing is ever restored over a file.

Overwrites with a version instead: a **repair** (`repaired`, `sub_bak`) and a
**combine** that replaces an existing combined file (`combined`,
`combined_replaced`, `sub_bak`); without a backup neither writes.

**Not undoable, on purpose:** `permanent_delete` in a cleanup rule or the
orphan delete records `deleted` without undo; emptying the trash and purging
backups delete the undo copies themselves.
