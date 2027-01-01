"""Remux routes — remove subtitle streams from video containers.

POST /api/v1/library/episodes/<ep_id>/tracks/<index>/remove-from-container
    Start an async remux job to strip the subtitle stream.
    Body: { "subtitle_track_index": int }   (optional; derived from index if omitted)

GET  /api/v1/remux/jobs
    List recent remux jobs (in-memory, cleared on restart).

GET  /api/v1/remux/jobs/<job_id>
    Get status of a single remux job.

GET  /api/v1/remux/backups
    List all .bak files under watched media directories.

POST /api/v1/remux/backups/cleanup
    Trigger backup cleanup (honours remux_backup_retention_days).
    Optional body: { "dry_run": true }
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, jsonify, request

from config import get_settings
from error_utils import internal_error_response
from remux import FileIdentity, RemuxError, file_identity, get_media_streams, remove_subtitle_stream
from remux.backup_cleanup import cleanup_old_backups, list_backups
from routes._instance import SERIES, request_instance
from security_utils import is_safe_path
from services.action_log import record_action
from services.action_log_undo import remux_bak_undo

bp = Blueprint("remux", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="remux")
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_video_path(ep_id: int) -> str | None:
    from services.episode_video_path import resolve_episode_video_path

    return resolve_episode_video_path(ep_id, request_instance(SERIES))


def _resolve_stream_by_index(streams: list[dict], index: int) -> tuple[int, dict] | None:
    """Match UI track indexes from routes.tracks._build_track_list.

    ffprobe stream IDs are usually contiguous, but they are not guaranteed to be
    equal to the stream list position. The track UI sends the normalized stream
    id, so remux actions must resolve the stream the same way as the list route.
    """
    seen: set[int] = set()
    for position, stream in enumerate(streams):
        stream_index = stream.get("index", position)
        if stream_index in seen:
            stream_index = position
        seen.add(stream_index)
        if stream_index == index:
            return position, stream
    return None


def _update_job(
    job_id: str, status: str, result: dict | None = None, error: str | None = None
) -> None:
    with _jobs_lock:
        _jobs[job_id] = {"status": status, "result": result, "error": error}
    try:
        from app import socketio

        socketio.emit(
            "remux_job_update",
            {"job_id": job_id, "status": status, "result": result, "error": error},
        )
    except Exception as exc:
        logger.debug("SocketIO emit remux_job_update failed: %s", exc)


def _arr_pause(pause: bool) -> None:
    """Signal Sonarr/Radarr to pause/resume folder monitoring if configured."""
    settings = get_settings()
    if not getattr(settings, "remux_arr_pause_enabled", True):
        return
    try:
        from sonarr_client import get_sonarr_client

        client = get_sonarr_client()
        if client and hasattr(client, "set_monitoring"):
            client.set_monitoring(not pause)
    except Exception as exc:
        logger.debug("arr pause/resume skipped: %s", exc)


def _media_paths() -> list[str]:
    """Compat shim — implementation moved to
    :func:`services.trash_locations.media_paths`."""
    from services.trash_locations import media_paths

    return media_paths()


def _trash_paths() -> list[str]:
    """Compat shim — implementation moved to
    :func:`services.trash_locations.remux_trash_paths`.

    Kept because cleanup_scheduler, routes.trash and many tests
    reference/patch ``routes.remux._trash_paths``.
    """
    from services.trash_locations import remux_trash_paths

    return remux_trash_paths()


# ---------------------------------------------------------------------------
# Async job runner
# ---------------------------------------------------------------------------


def _run_remux(
    job_id: str,
    video_path: str,
    stream_index: int,
    subtitle_track_index: int,
    *,
    ep_id: int | None = None,
    language: str | None = None,
    expected_identity: FileIdentity | None = None,
) -> None:
    settings = get_settings()
    use_reflink = getattr(settings, "remux_use_reflink", True)
    trash_dir = getattr(settings, "remux_trash_dir", ".sublarr")
    _update_job(job_id, "running")
    _arr_pause(True)
    try:
        bak_path = remove_subtitle_stream(
            video_path=video_path,
            stream_index=stream_index,
            subtitle_track_index=subtitle_track_index,
            use_reflink=use_reflink,
            trash_dir=trash_dir,
            expected_identity=expected_identity,
        )
        if bak_path is None:
            _update_job(job_id, "failed", error="Track kept by the hardlink policy")
            return
        _update_job(job_id, "completed", result={"backup_path": bak_path, "video_path": video_path})
        logger.info("Remux job %s completed — backup: %s", job_id, bak_path)
        # Own executor thread: no request context, so the trigger is explicit.
        record_action(
            "track_stripped",
            trigger="manual",
            file_path=video_path,
            episode_id=ep_id,
            language=language,
            params={"stream_index": stream_index},
            details={"removed": [{"index": stream_index, "language": language}]},
            **remux_bak_undo(bak_path),
        )
    except RemuxError as exc:
        _update_job(job_id, "failed", error="Remux failed")
        logger.error("Remux job %s failed: %s", job_id, exc)
    except Exception:
        _update_job(job_id, "failed", error="Unexpected error")
        logger.exception("Remux job %s unexpected error", job_id)
    finally:
        _arr_pause(False)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@bp.route(
    "/library/episodes/<int(signed=True):ep_id>/tracks/<int:index>/remove-from-container",
    methods=["POST"],
)
def remove_track_from_container(ep_id: int, index: int):
    """Start an async remux job to remove subtitle track `index` from the video container."""
    body = request.get_json(force=True, silent=True) or {}
    subtitle_track_index = body.get("subtitle_track_index")

    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        return jsonify({"error": "Video file not found on disk: " + video_path}), 404

    # Verify that track index is a subtitle stream
    try:
        identity = file_identity(video_path)
        probe = get_media_streams(video_path, use_cache=False)
    except RuntimeError as exc:
        logger.exception("Failed to probe video file: %s", exc)
        return jsonify({"error": "Failed to probe video file"}), 500
    except Exception:
        return jsonify({"error": "Internal server error"}), 500

    streams = probe.get("streams", [])
    resolved = _resolve_stream_by_index(streams, index)
    if resolved is None:
        return jsonify({"error": f"Stream index {index} out of range"}), 400
    stream_position, target = resolved
    if target.get("codec_type") != "subtitle":
        return jsonify({"error": f"Stream {index} is not a subtitle stream"}), 400

    # Derive subtitle_track_index (0-based within subtitle streams) if not supplied
    if subtitle_track_index is None:
        subtitle_track_index = sum(
            1 for s in streams[:stream_position] if s.get("codec_type") == "subtitle"
        )
    stream_index = target.get("index", stream_position)

    job_id = str(uuid.uuid4())
    with _jobs_lock:
        _jobs[job_id] = {"status": "queued", "result": None, "error": None}

    _executor.submit(
        _run_remux,
        job_id,
        video_path,
        stream_index,
        subtitle_track_index,
        # Negative ids are standalone episodes, not Sonarr episode ids.
        ep_id=ep_id if ep_id > 0 else None,
        language=(target.get("tags") or {}).get("language"),
        expected_identity=identity,
    )
    return jsonify({"job_id": job_id, "status": "queued"}), 202


@bp.route(
    "/library/episodes/<int(signed=True):ep_id>/tracks/<int:index>/set-default", methods=["POST"]
)
def set_track_default(ep_id: int, index: int):
    """Make stream `index` the default track for its type (audio/subtitle).

    Header-only edit via mkvpropedit (no remux): sets flag-default=1 on the
    target and 0 on all other tracks of the same type, so exactly one default
    remains. Fast and preserves the file's permissions.
    """
    import subprocess

    from remux import _safe_arg_path

    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        return jsonify({"error": "Video file not found on disk"}), 404

    try:
        identity = file_identity(video_path)
        probe = get_media_streams(video_path, use_cache=False)
    except Exception:
        return jsonify({"error": "Failed to probe video file"}), 500

    streams = probe.get("streams", [])
    resolved = _resolve_stream_by_index(streams, index)
    if resolved is None:
        return jsonify({"error": f"Stream index {index} out of range"}), 400
    stream_position, target = resolved
    ctype = target.get("codec_type")
    if ctype not in ("audio", "subtitle"):
        return jsonify({"error": "Only audio or subtitle tracks can be set as default"}), 400

    sel = {"audio": "a", "subtitle": "s"}[ctype]
    # mkvpropedit selectors are 1-based per track type.
    edits: list[str] = []
    type_position = 0
    for position, s in enumerate(streams):
        if s.get("codec_type") == ctype:
            type_position += 1
            flag = "1" if position == stream_position else "0"
            edits += ["--edit", f"track:{sel}{type_position}", "--set", f"flag-default={flag}"]

    cmd = ["mkvpropedit", _safe_arg_path(video_path), *edits]
    try:
        if file_identity(video_path) != identity:
            return jsonify({"error": "Video changed during probe, reload the tracks"}), 409
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as exc:
        logger.exception("mkvpropedit set-default failed: %s", exc)
        return jsonify({"error": "mkvpropedit invocation failed"}), 500
    if result.returncode != 0:
        logger.error("mkvpropedit set-default rc=%s: %s", result.returncode, result.stderr)
        return jsonify({"error": "mkvpropedit failed"}), 500
    # A header flag only: reverting it is setting another default, no backup.
    record_action(
        "default_track_set",
        file_path=video_path,
        episode_id=ep_id if ep_id > 0 else None,
        language=(target.get("tags") or {}).get("language"),
        params={"index": index, "codec_type": ctype},
    )
    return jsonify({"changed": True, "index": index, "codec_type": ctype}), 200


@bp.route("/remux/jobs", methods=["GET"])
def list_remux_jobs():
    """Return all recent remux jobs."""
    with _jobs_lock:
        jobs = [{"job_id": jid, **info} for jid, info in _jobs.items()]
    return jsonify({"jobs": jobs}), 200


@bp.route("/remux/jobs/<job_id>", methods=["GET"])
def get_remux_job(job_id: str):
    """Return the status of a single remux job."""
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404
    return jsonify({"job_id": job_id, **job}), 200


@bp.route("/remux/backups", methods=["GET"])
def list_remux_backups():
    """List all .bak backup files in the configured trash directory."""
    settings = get_settings()
    retention_days = getattr(settings, "remux_backup_retention_days", 7)
    backups = list_backups(_trash_paths(), retention_days=retention_days)
    return jsonify({"backups": backups, "count": len(backups)}), 200


@bp.route("/remux/backups/cleanup", methods=["POST"])
def trigger_backup_cleanup():
    """Delete .bak files older than remux_backup_retention_days."""
    body = request.get_json(force=True, silent=True) or {}
    dry_run = bool(body.get("dry_run", False))
    settings = get_settings()
    retention_days = getattr(settings, "remux_backup_retention_days", 7)

    if dry_run:
        # Just list what would be deleted
        import time

        from remux.backup_cleanup import _iter_bak_files, backup_created_at

        cutoff = time.time() - retention_days * 86400
        would_delete = []
        for bak_path in _iter_bak_files(_trash_paths()):
            try:
                # Must match cleanup_old_backups exactly, or the preview lies.
                if backup_created_at(bak_path) < cutoff:
                    would_delete.append(bak_path)
            except OSError:
                pass
        return jsonify(
            {"dry_run": True, "would_delete": would_delete, "count": len(would_delete)}
        ), 200

    result = cleanup_old_backups(_trash_paths(), retention_days)
    return jsonify(result), 200


@bp.route("/remux/backups/restore", methods=["POST"])
def restore_backup():
    """Restore a backup file to its original video path.

    Body: {
        "backup_path": "/path/to/trash/...",
        "video_path": "/path/to/original.mkv",
        "delete_sidecars": false   # optional: also purge sidecar trash batches for this video
    }

    The original video (the remuxed file) is deleted and the backup is moved back.
    Both paths are validated against the configured media/trash directories.
    """
    body = request.get_json(force=True, silent=True) or {}
    backup_path = body.get("backup_path", "")
    video_path = body.get("video_path", "")
    delete_sidecars = bool(body.get("delete_sidecars", False))

    if not backup_path or not video_path:
        return jsonify({"error": "backup_path and video_path are required"}), 400

    # Security: backup must be inside a known trash dir.
    # is_safe_path(file_path, base_dir) — user-supplied path is the candidate,
    # trusted dirs are the base. Reversed args used to silently pass when
    # backup_path was set to "/" or any prefix of a trash dir.
    trash_dirs = _trash_paths()
    if not any(is_safe_path(backup_path, td) for td in trash_dirs):
        return jsonify({"error": "backup_path is outside the configured trash directory"}), 403

    # Security: restore target must be inside a known media path.
    media_dirs = _media_paths()
    if not any(is_safe_path(video_path, md) for md in media_dirs):
        return jsonify({"error": "video_path is outside the configured media directory"}), 403

    if not os.path.exists(backup_path):
        return jsonify({"error": "Backup file not found: " + backup_path}), 404
    if not os.path.exists(video_path):
        return jsonify({"error": "Video file not found (already deleted?): " + video_path}), 404

    # A backup restores only onto the video it was taken from: the central
    # trash keeps basenames only, and a same-named video elsewhere was once
    # offered and overwritten (#47).
    from remux.backup_cleanup import read_origin, restore_backup_file

    origin = read_origin(backup_path)
    if origin is None or os.path.normpath(origin) != os.path.normpath(video_path):
        return jsonify({"error": "video_path is not the original of this backup"}), 409

    try:
        # Replace the remuxed file with the backup (atomic on same filesystem)
        restore_backup_file(backup_path, video_path)
        logger.info("Remux restore: %s → %s", backup_path, video_path)
    except OSError as exc:
        logger.error("Remux restore failed: %s", exc)
        return internal_error_response("Restore failed")

    sidecars_deleted = 0
    if delete_sidecars:
        sidecars_deleted = _purge_sidecars_for_video(video_path)
    # The backup is consumed by the restore: nothing left to undo with.
    record_action(
        "remux_restored",
        file_path=video_path,
        params={"sidecars_deleted": sidecars_deleted},
        details={"backup_path": backup_path},
    )

    return jsonify(
        {
            "restored": video_path,
            "backup_removed": backup_path,
            "sidecars_deleted": sidecars_deleted,
        }
    ), 200


@bp.route("/remux/backups/delete", methods=["POST"])
def delete_backup():
    """Permanently delete a single MKV backup file.

    Body: { "backup_path": "/path/to/trash/..." }
    """
    body = request.get_json(force=True, silent=True) or {}
    backup_path = body.get("backup_path", "")

    if not backup_path:
        return jsonify({"error": "backup_path is required"}), 400

    trash_dirs = _trash_paths()
    if not any(is_safe_path(backup_path, td) for td in trash_dirs):
        return jsonify({"error": "backup_path is outside the configured trash directory"}), 403

    if not os.path.exists(backup_path):
        return jsonify({"error": "Backup file not found"}), 404

    try:
        os.remove(backup_path)
        from remux.backup_cleanup import remove_origin

        remove_origin(backup_path)
        logger.info("MKV backup deleted: %s", backup_path)
    except OSError as exc:
        logger.error("Failed to delete MKV backup: %s", exc)
        return internal_error_response("Delete failed")
    record_action(
        "deleted",
        file_path=backup_path,
        summary_key="remux_backup_deleted",
        details={"kind": "remux_backup"},
    )

    return jsonify({"deleted": backup_path}), 200


def _is_sidecar_of(original: str, video_path: str) -> bool:
    """True when ``original`` is a sidecar of ``video_path`` (same folder and base)."""
    from subtitle_filename import (
        parse_combined_filename,
        parse_sidecar_of,
        parse_subtitle_filename,
    )

    if os.path.dirname(original) != os.path.dirname(video_path):
        return False
    stem = os.path.splitext(os.path.basename(video_path))[0]
    if parse_sidecar_of(original, stem) is not None:
        return True
    parsed = parse_subtitle_filename(original)
    if parsed is not None:
        return parsed.base == stem
    name = os.path.basename(original)
    return name.startswith(stem + ".") and parse_combined_filename(original) is not None


def _purge_sidecars_for_video(video_path: str) -> int:
    """Delete the trashed sidecars of ``video_path`` from the sidecar trash.

    Only this video's files go: a batch that also holds other episodes'
    sidecars keeps them, with its manifest rewritten (#48). A batch left
    empty is removed. Returns the number of batches touched.
    """
    import shutil

    settings = get_settings()
    media_path = getattr(settings, "media_path", "")
    if not media_path:
        return 0

    try:
        from routes.subtitles import _get_trash_root, _read_manifest
    except ImportError:
        logger.warning("Cannot import sidecar helpers for purge")
        return 0

    trash_root = _get_trash_root(media_path)
    if not os.path.isdir(trash_root):
        return 0

    from services.sidecar_trash import write_manifest

    touched = 0
    for entry in os.scandir(trash_root):
        if not entry.is_dir():
            continue
        manifest = _read_manifest(entry.path)
        if manifest is None:
            continue
        files = manifest.get("files", [])
        own = [f for f in files if _is_sidecar_of(f.get("original", ""), video_path)]
        if not own:
            continue
        rest = [f for f in files if f not in own]
        try:
            if not rest:
                shutil.rmtree(entry.path)
            else:
                for f in own:
                    trashed = f.get("trashed", "")
                    # The manifest sits on a user-writable share: never delete
                    # outside the trash, whatever it claims.
                    if trashed and is_safe_path(trashed, trash_root) and os.path.exists(trashed):
                        os.remove(trashed)
                write_manifest(
                    entry.path,
                    manifest["batch_id"],
                    rest,
                    series_name=manifest.get("series_name") or "",
                    language=manifest.get("language") or "",
                    created_at=manifest.get("created_at"),
                )
            logger.info(
                "Purged %d sidecar(s) of %s from trash batch %s", len(own), video_path, entry.name
            )
            touched += 1
        except OSError as exc:
            logger.warning("Failed to purge sidecar batch %s: %s", entry.name, exc)

    return touched
