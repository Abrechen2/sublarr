"""The central action log: one ``record_action`` call per thing Sublarr did.

Contract and action list: docs/ACTION_LOG.md. Every writer, automatic or
manual, calls ``record_action``; it fills in what the caller did not know
(subject title and ids from the file path, the trigger and the scheduled job
from the current thread) and never raises into the caller.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import PurePosixPath

logger = logging.getLogger(__name__)

# group -> actions. A history filter chip is a group; the statistics count
# per action. Adding an action: put it in exactly one group and add its
# history.summary.<action> string (DE + EN) to the frontend.
ACTION_GROUPS: dict[str, tuple[str, ...]] = {
    "download": (
        "downloaded",
        "upgraded",
        "uploaded",
        "combined",
        "transcribed",
        "mt_approved",
        "rolled_back",
    ),
    "translation": ("translated", "retranslated"),
    "extraction": ("extracted",),
    "cleanup": (
        "hi_removed",
        "credits_removed",
        "common_fixes_applied",
        "signs_cleaned",
        "stream_swept",
        "audio_cleaned",
        "track_stripped",
        "foreign_tracks_stripped",
        "duplicates_removed",
        "orphans_removed",
        "cleanup_rule_applied",
    ),
    "delete": ("trashed", "deleted", "trash_purged", "backups_pruned"),
    "scan": ("scanned", "searched", "health_scanned"),
    "sync": ("synced",),
    "repair": (
        "repaired",
        "health_fixed",
        "requeued",
        "edited",
        "timing_adjusted",
        "converted",
        "default_track_set",
        "sidecar_moved",
    ),
    "other": ("trash_restored", "remux_restored", "nfo_exported", "undone", "other"),
}
ACTIONS: frozenset[str] = frozenset(a for actions in ACTION_GROUPS.values() for a in actions)
_GROUP_OF: dict[str, str] = {a: g for g, actions in ACTION_GROUPS.items() for a in actions}

TRIGGERS: frozenset[str] = frozenset({"schedule", "manual", "webhook", "automation"})

# How an action can be reverted; the undo endpoint (package D) dispatches on
# this. See docs/ACTION_LOG.md for what undo_ref holds per kind.
UNDO_KINDS: frozenset[str] = frozenset(
    {"trash_batch", "sub_bak", "remux_bak", "health_fix", "db", "sidecar_move"}
)

# Kinds that revert a file in place: the row keeps the file revision as
# it was right after the action, so the undo can tell newer work from it.
_FINGERPRINTED_KINDS = frozenset({"sub_bak", "remux_bak", "health_fix", "sidecar_move"})
#: details key of that fingerprint; the leading underscore hides it in the UI.
UNDO_TARGET_KEY = "_undo_target"

# Legacy event_type per group, so ?type= and old readers keep matching.
_EVENT_TYPE_OF_GROUP = {
    "download": "download",
    "translation": "translate",
    "extraction": "extract",
    "delete": "delete",
}

_LEGACY_DETAIL_ACTIONS = {"stream_sweep": "stream_swept", "audio_cleanup": "audio_cleaned"}
_LEGACY_EVENT_ACTIONS = {
    "download": "downloaded",
    "translate": "translated",
    "extract": "extracted",
    "delete": "trashed",
    "scan": "scanned",
    "search": "searched",
}

# Folder names that sit between a series folder and its episodes.
_SEASON_DIR = re.compile(r"^(season|staffel|saison|series|specials?|s)[\s._-]*\d*$", re.IGNORECASE)
_TITLE_SUFFIX = re.compile(r"\s*\[[A-Za-z-]{2,8}\]$")
_WEBHOOK_PATH = re.compile(r"/webhook/")


# Trigger for work in a background thread, which has neither a request nor a
# scheduler run to infer it from. Set it where the thread starts.
_TRIGGER_SCOPE: ContextVar[str | None] = ContextVar("action_log_trigger", default=None)


@contextmanager
def action_trigger(trigger: str) -> Iterator[None]:
    """Every ``record_action`` inside this block without its own ``trigger=`` uses ``trigger``.

    Context variables do not cross into new threads: enter it inside the
    thread's function, e.g. ``with app.app_context(), action_trigger("manual"):``.
    """
    token = _TRIGGER_SCOPE.set(trigger)
    try:
        yield
    finally:
        _TRIGGER_SCOPE.reset(token)


def current_trigger() -> str | None:
    """The trigger a ``record_action`` here would infer; hand it to a background thread."""
    try:
        return _TRIGGER_SCOPE.get() or _infer_trigger(_current_job())
    except Exception:  # noqa: BLE001 — only a label
        return None


def group_of(action: str | None) -> str:
    return _GROUP_OF.get(action or "", "other")


def event_type_of(action: str) -> str:
    """The legacy event_type for a new-style row."""
    if action == "searched":
        return "search"
    group = group_of(action)
    return _EVENT_TYPE_OF_GROUP.get(group, group)


def action_from_legacy(event_type: str, status: str | None, details: dict | None) -> str:
    """The action an old-style ``log_activity`` call stands for.

    Migration al1_action_log keeps a frozen copy for its backfill.
    """
    detail_action = (details or {}).get("action") if isinstance(details, dict) else None
    if detail_action in _LEGACY_DETAIL_ACTIONS:
        return _LEGACY_DETAIL_ACTIONS[detail_action]
    if event_type == "download" and status == "rollback":
        return "rolled_back"
    return _LEGACY_EVENT_ACTIONS.get(event_type, "other")


def title_from_path(path: str | None) -> str | None:
    """Best guess at the series/movie folder of a media path."""
    if not path:
        return None
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if len(parts) < 2:
        return None
    parent = parts[-2]
    if _SEASON_DIR.match(parent) and len(parts) >= 3:
        parent = parts[-3]
    return parent if parent not in ("/", "") else None


def _clean_wanted_title(title: str | None) -> str | None:
    """'Frieren — S01E02 [DE]' -> 'Frieren'."""
    if not title:
        return None
    title = title.split(" — ")[0]
    return _TITLE_SUFFIX.sub("", title).strip() or None


def _wanted_subject(file_path: str) -> dict:
    """Title and ids of the wanted item for this video, or one in its folder."""
    from sqlalchemy import func

    from db.models.core import WantedItem
    from extensions import db

    exact = True
    row = db.session.query(WantedItem).filter(WantedItem.file_path == file_path).first()
    if row is None:
        exact = False
        folder = str(PurePosixPath(file_path.replace("\\", "/")).parent) + "/"
        row = (
            db.session.query(WantedItem)
            .filter(func.substr(WantedItem.file_path, 1, len(folder)) == folder)
            .first()
        )
    if row is None:
        return {}
    out = {
        "subject_title": _clean_wanted_title(row.title),
        "series_id": row.sonarr_series_id,
        "movie_id": row.radarr_movie_id,
        "standalone_series_id": row.standalone_series_id,
        "standalone_movie_id": row.standalone_movie_id,
        "instance_name": row.instance_name,
    }
    if exact:
        out["episode_id"] = row.sonarr_episode_id
    return out


def _title_for_ids(fields: dict) -> str | None:
    from sqlalchemy import text

    from extensions import db

    lookups = (
        ("standalone_series_id", "SELECT title FROM standalone_series WHERE id = :id LIMIT 1"),
        ("standalone_movie_id", "SELECT title FROM standalone_movies WHERE id = :id LIMIT 1"),
        ("series_id", "SELECT title FROM wanted_items WHERE sonarr_series_id = :id LIMIT 1"),
        ("movie_id", "SELECT title FROM wanted_items WHERE radarr_movie_id = :id LIMIT 1"),
    )
    for key, sql in lookups:
        if fields.get(key) is None:
            continue
        row = db.session.execute(text(sql), {"id": fields[key]}).fetchone()
        if row and row[0]:
            return _clean_wanted_title(str(row[0]))
    return None


def _resolve_subject(fields: dict) -> None:
    """Fill subject_title and ids the caller left out. Mutates ``fields`` (our own copy)."""
    path = fields.get("file_path")
    has_ids = any(
        fields.get(k) is not None
        for k in ("series_id", "movie_id", "standalone_series_id", "standalone_movie_id")
    )
    if path and (not has_ids or not fields.get("subject_title")):
        for key, value in _wanted_subject(path).items():
            if fields.get(key) is None and value is not None:
                fields[key] = value
    if not fields.get("subject_title"):
        fields["subject_title"] = _title_for_ids(fields) or title_from_path(path)


def file_fingerprint(path: str, *, video: bool = False) -> dict | None:
    """Identify a subtitle by its bytes. Avoid rereading multi-GB videos on preflight."""
    from utils.file_revision import file_sha256, regular_stat, video_revision

    try:
        if video:
            return {"path": path, "video_revision": list(video_revision(path))}
        st = regular_stat(path)
        fields = {"path": path, "size": st.st_size, "mtime_ns": st.st_mtime_ns}
        return {**fields, "sha256": file_sha256(path)}
    except OSError:
        return None


def _with_undo_target(
    details: dict | None, undo_kind: str | None, path: str | None, ref: str | None
):
    if undo_kind not in _FINGERPRINTED_KINDS or not path:
        return details
    moved_sha = details.get("_moved_sha256") if undo_kind == "sidecar_move" and details else None
    if moved_sha:
        # Recorded before the move, so the file may not be there yet; and a new
        # download might replace it before anyone looks. Only the bytes that were
        # moved may move back, whatever is at the path now.
        return {**details, UNDO_TARGET_KEY: {"path": path, "sha256": moved_sha}}
    video = undo_kind == "remux_bak"
    if undo_kind == "health_fix":
        from services.cleanup_executors import VIDEO_EXTENSIONS

        video = PurePosixPath(path).suffix.lower() in VIDEO_EXTENSIONS
    fingerprint = file_fingerprint(path, video=video)
    if fingerprint is None:
        return details
    if undo_kind in {"sub_bak", "remux_bak"} and ref:
        fingerprint["backup"] = file_fingerprint(ref, video=video)
    return {**(details or {}), UNDO_TARGET_KEY: fingerprint}


def _current_job() -> str | None:
    from services.scheduler.cancellation import current_run_label

    label = current_run_label()
    return label.rsplit(":", 1)[0] if label else None


def _infer_trigger(job_id: str | None) -> str | None:
    if job_id:
        return "schedule"
    from flask import has_request_context, request

    if has_request_context():
        return "webhook" if _WEBHOOK_PATH.search(request.path) else "manual"
    return None


def record_action(
    action: str,
    *,
    status: str = "success",
    trigger: str | None = None,
    file_path: str | None = None,
    series_id: int | None = None,
    movie_id: int | None = None,
    episode_id: int | None = None,
    standalone_series_id: int | None = None,
    standalone_movie_id: int | None = None,
    instance_name: str | None = None,
    subject_title: str | None = None,
    language: str | None = None,
    summary_key: str | None = None,
    params: dict | None = None,
    details: dict | None = None,
    job_run_id: int | None = None,
    undo_kind: str | None = None,
    undo_ref: str | None = None,
    undo_expires_at: datetime | None = None,
    event_type: str | None = None,
) -> int | None:
    """Write one action-log row; return its id, or None when it could not be written.

    Never raises: the action already happened, and losing its log line must
    not fail it. Every failure is logged as a warning with its cause.
    """
    try:
        if action not in ACTIONS:
            logger.warning("action log: unknown action %r (recorded as given)", action)
        if trigger is not None and trigger not in TRIGGERS:
            logger.warning("action log: unknown trigger %r for %s, dropped", trigger, action)
            trigger = None
        if undo_kind is not None and undo_kind not in UNDO_KINDS:
            logger.warning(
                "action log: unknown undo_kind %r for %s, recorded without undo", undo_kind, action
            )
            undo_kind = undo_ref = undo_expires_at = None
        job_id = _current_job()
        fields = {
            "event_type": event_type or event_type_of(action),
            "action": action,
            "status": status,
            "triggered_by": trigger or _TRIGGER_SCOPE.get() or _infer_trigger(job_id),
            "job_id": job_id,
            "job_run_id": job_run_id,
            "file_path": file_path,
            "series_id": series_id,
            "movie_id": movie_id,
            "episode_id": episode_id,
            "standalone_series_id": standalone_series_id,
            "standalone_movie_id": standalone_movie_id,
            "instance_name": instance_name,
            "subject_title": subject_title,
            "language": (language or None) and str(language)[:16],
            "summary_key": summary_key or action,
            "params": params,
            "details": _with_undo_target(details, undo_kind, file_path, undo_ref),
            "undo_kind": undo_kind,
            "undo_ref": undo_ref if undo_kind else None,
            "undo_expires_at": undo_expires_at if undo_kind else None,
        }
        try:
            _resolve_subject(fields)
        except Exception as exc:  # noqa: BLE001 — a missing title must not cost the row
            logger.warning("action log: could not resolve the subject of %s: %s", action, exc)
            fields["subject_title"] = fields.get("subject_title") or title_from_path(file_path)

        from db.repositories.activity import ActivityLogRepository

        row_id = ActivityLogRepository().insert(**fields)
        if undo_kind == "sub_bak" and undo_ref and status != "failed":
            from services.subtitle_versions import prune_after_change

            try:
                prune_after_change(undo_ref)
            except Exception as exc:  # noqa: BLE001 — the row is written, tidying can wait
                logger.warning("action log: old versions of %s not pruned: %s", file_path, exc)
        return row_id
    except Exception as exc:  # noqa: BLE001 — the log is a record of work already done
        logger.warning("action log: %s for %s not recorded: %s", action, file_path, exc)
        return None
