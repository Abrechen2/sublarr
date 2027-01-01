"""Video sync routes — async subtitle synchronization against video or reference subtitle.

POST /api/v1/tools/video-sync          → start sync job, returns { job_id }
GET  /api/v1/tools/video-sync/engines  → available engines { ffsubsync, alass }
GET  /api/v1/tools/video-sync/<job_id> → job status
"""

import contextlib
import logging
import os
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

from flask import Blueprint, current_app, jsonify, request

from arr_errors import outages_raise
from error_utils import internal_error_response
from extensions import limiter
from routes._instance import (
    MOVIE,
    SERIES,
    configured_instance_names,
    validated_instance,
)

bp = Blueprint("video_sync", __name__, url_prefix="/api/v1/tools")
logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="video-sync")
_jobs: dict = {}
_batch_for: dict[str, str] = {}
_jobs_lock = threading.Lock()


def _submit_sync(app, *args) -> None:
    """Submit a sync job, wrapping ``_run_sync`` in the Flask app context.

    Worker threads spawned by ``ThreadPoolExecutor`` do NOT inherit the request
    app context. ``sync_with_ffsubsync`` / ``sync_with_alass`` touch the DB via
    ``write_sync_job_run`` and trigger ``post_processing.after_sync`` hooks —
    both require an active app context. Without this wrapper both calls log
    ``Working outside of application context`` and swallow silently, so the
    ``sync_job_runs`` audit table never receives manual-sync rows and no
    after_sync pipeline ever fires (see ``feedback_flask_app_context_in_threads``).
    """

    def _runner() -> None:
        with app.app_context():
            _run_sync(*args)

    _executor.submit(_runner)


def _update_job(
    job_id: str, status: str, result: dict | None = None, error: str | None = None
) -> None:
    with _jobs_lock:
        # Keep one small result per batch, not one retained path per library file.
        batch_id = _batch_for.get(job_id)
        if batch_id is None:
            _jobs[job_id] = {"status": status, "result": result, "error": error}
        elif status in ("completed", "failed"):
            del _batch_for[job_id]
            counts = {**_jobs[batch_id]["result"]}
            counts[status] += 1
            done = counts["completed"] + counts["failed"] == counts["total"]
            _jobs[batch_id] = {"status": "completed" if done else "running", "result": counts}
    try:
        from app import socketio

        socketio.emit(
            "sync_job_update",
            {
                "job_id": job_id,
                "status": status,
                "result": result,
                "error": error,
            },
        )
    except Exception as exc:
        logger.debug("SocketIO emit sync_job_update failed: %s", exc)


class _InvalidReferenceError(ValueError):
    """The selected stream cannot be used as a text reference."""


def _valid_selection(index, video, reference) -> bool:
    return index is None or (type(index) is int and index >= 0 and bool(video) and not reference)


@contextlib.contextmanager
def _reference(video: str | None, path: str | None, index: int | None):
    """Use exactly the same stream numbering as the episode track selector."""
    if index is None:
        yield path
        return

    from ass_utils import extract_subtitle_stream, get_media_streams
    from routes.tracks import _build_track_list, _find_track

    if not video:
        raise _InvalidReferenceError
    streams = get_media_streams(video).get("streams", [])
    track = _find_track(_build_track_list(streams), index)
    if (
        not track
        or track["codec_type"] != "subtitle"
        or track["codec"]
        not in {"ass", "ssa", "srt", "subrip", "webvtt", "mov_text", "microdvd", "text"}
    ):
        raise _InvalidReferenceError
    # ffmpeg's 0:s:N counts *all* subtitle streams, including bitmap tracks.
    fmt = "ass" if track["codec"] in ("ass", "ssa") else "srt"
    with tempfile.TemporaryDirectory(prefix="sync-reference-") as work:
        ref = os.path.join(work, f"reference.{fmt}")
        extract_subtitle_stream(video, {"sub_index": track["sub_index"], "format": fmt}, ref)
        yield ref


class _PreviewOptions(TypedDict, total=False):
    preview_id: str


def _run_sync(
    job_id: str,
    engine: str,
    subtitle_path: str,
    video_path: str | None,
    reference_path: str | None,
    reference_track_index: int | None,
    preview_id: str | None = None,
) -> None:
    from services import video_sync as sync
    from services.sync_write import StalePreviewError

    options: _PreviewOptions = {"preview_id": preview_id} if preview_id else {}
    _update_job(job_id, "running")
    try:
        with _jobs_lock:
            bulk = job_id in _batch_for
        if bulk:
            from db.quality import is_user_modified

            if is_user_modified(subtitle_path) or os.path.islink(subtitle_path):
                _update_job(job_id, "failed", error="protected")
                return
        if engine == "ffsubsync":
            if not video_path:
                raise _InvalidReferenceError
            result = sync.sync_with_ffsubsync(subtitle_path, video_path, **options)
        elif engine == "alass":
            with _reference(video_path, reference_path, reference_track_index) as ref:
                if not ref:
                    raise _InvalidReferenceError
                result = sync.sync_with_alass(subtitle_path, ref, **options)
        else:
            raise ValueError(f"Unknown engine: {engine!r}")
        _update_job(job_id, "completed", result=result)
    except StalePreviewError:
        _update_job(job_id, "failed", error="stale")
    except _InvalidReferenceError:
        _update_job(job_id, "failed", error="reference")
    except sync.SyncUnavailableError:
        _update_job(job_id, "failed", error="unavailable")
    except sync.SubtitleLengthMismatchError:
        _update_job(job_id, "failed", error="length")
    except sync.SyncShiftRejectedError:
        _update_job(job_id, "failed", error="offset")
    except sync.SyncSanityThresholdError:
        _update_job(job_id, "failed", error="rejected")
    except Exception:
        logger.exception("Sync job %s failed", job_id)
        _update_job(job_id, "failed", error="failed")


@bp.route("/video-sync/engines", methods=["GET"])
def get_engines():
    """Return which sync engines are available."""
    from services.video_sync import get_available_engines

    return jsonify(get_available_engines())


@bp.route("/video-sync", methods=["POST"])
def start_sync():
    """Start an async video sync job.

    Body:
        file_path (str): subtitle file to sync — required
        engine (str): "ffsubsync" | "alass" — default "ffsubsync"
        video_path (str): required for ffsubsync
        reference_path (str): pre-extracted reference subtitle for alass
        reference_track_index (int): stream index to auto-extract as alass reference
    """
    data = request.get_json(force=True, silent=True) or {}
    subtitle_path = data.get("file_path", "").strip()
    video_path = data.get("video_path", "").strip()
    engine = data.get("engine", "ffsubsync")
    reference_track_index = data.get("reference_track_index")
    reference_path = data.get("reference_path", "").strip()

    if not subtitle_path:
        return jsonify({"error": "file_path is required"}), 400

    # Security: ensure paths are under media_path. Use is_safe_path which
    # resolves symlinks via realpath — manual abspath/startswith does not.
    # Containment is checked before existence, so a 404 never confirms a path
    # outside media_path. reference_path is read by alass, so it is held to
    # the same root as in /video-sync/compare.
    from config import get_settings
    from security_utils import is_safe_path

    _s = get_settings()
    if not is_safe_path(subtitle_path, _s.media_path):
        return jsonify({"error": "file_path must be under the configured media_path"}), 403
    if video_path and not is_safe_path(video_path, _s.media_path):
        return jsonify({"error": "video_path must be under the configured media_path"}), 403
    if reference_path and not is_safe_path(reference_path, _s.media_path):
        return jsonify({"error": "reference_path must be under the configured media_path"}), 403
    if not os.path.exists(subtitle_path):
        return jsonify({"error": f"Subtitle file not found: {subtitle_path}"}), 404

    if engine == "ffsubsync":
        if not video_path:
            return jsonify({"error": "video_path is required for ffsubsync"}), 400
    elif engine == "alass":
        if not reference_path and reference_track_index is None:
            return jsonify(
                {"error": "reference_path or reference_track_index required for alass"}
            ), 400
    else:
        return jsonify({"error": f"Unknown engine: {engine!r}"}), 400

    if not _valid_selection(reference_track_index, video_path, reference_path):
        return jsonify(error="Select one reference and a valid video stream index"), 400

    preview_id = data.get("preview_id")
    if preview_id is not None and (
        not isinstance(preview_id, str)
        or len(preview_id) != 64
        or any(c not in "0123456789abcdef" for c in preview_id)
    ):
        return jsonify(error="Invalid preview identifier"), 400

    # Extract in the worker. Pulling a track can take longer than the HTTP timeout.
    job_id = str(uuid.uuid4())
    _update_job(job_id, "queued")
    _submit_sync(
        current_app._get_current_object(),
        job_id,
        engine,
        subtitle_path,
        video_path or None,
        reference_path or None,
        reference_track_index,
        preview_id,
    )

    return jsonify({"job_id": job_id}), 202


@bp.route("/video-sync/compare", methods=["POST"])
@limiter.limit("6 per minute")
def sync_compare_endpoint():
    """Non-destructively preview sync candidates for a side-by-side compare.

    Body:
        file_path (str): subtitle to preview — required
        video_path (str): reference video for ffsubsync (optional)
        reference_path (str): reference subtitle for alass (optional)
        reference_track_index (int): embedded reference in video_path instead of reference_path

    Runs the applicable engines WITHOUT overwriting the sidecar and returns
    ``{original, candidates, any_output}``. Applying a chosen candidate is the
    existing ``POST /video-sync`` job.
    """
    data = request.get_json(force=True, silent=True) or {}
    subtitle_path = data.get("file_path", "").strip()
    video_path = (data.get("video_path") or "").strip()
    reference_path = (data.get("reference_path") or "").strip()

    if not subtitle_path:
        return jsonify({"error": "file_path is required"}), 400
    if not video_path and not reference_path:
        return jsonify({"error": "video_path or reference_path is required"}), 400

    from config import get_settings
    from security_utils import is_safe_path

    # Containment before existence (see start_sync).
    _s = get_settings()
    if not is_safe_path(subtitle_path, _s.media_path):
        return jsonify({"error": "file_path must be under the configured media_path"}), 403
    if video_path and not is_safe_path(video_path, _s.media_path):
        return jsonify({"error": "video_path must be under the configured media_path"}), 403
    if reference_path and not is_safe_path(reference_path, _s.media_path):
        return jsonify({"error": "reference_path must be under the configured media_path"}), 403
    if not os.path.exists(subtitle_path):
        return jsonify({"error": f"Subtitle file not found: {subtitle_path}"}), 404

    reference_track_index = data.get("reference_track_index")
    if not _valid_selection(reference_track_index, video_path, reference_path):
        return jsonify(error="Select one reference and a valid video stream index"), 400

    from services.sync_preview import sync_compare

    try:
        with _reference(video_path, reference_path or None, reference_track_index) as ref:
            result = sync_compare(
                subtitle_path,
                video_path=video_path or None,
                reference_path=ref,
            )
    except _InvalidReferenceError:
        return jsonify(error="Select a text subtitle track"), 400
    except Exception:  # pragma: no cover - defensive; per-engine errors are captured inside
        logger.exception("sync compare failed for %s", subtitle_path)
        return internal_error_response("Sync compare failed")

    return jsonify(result), 200


@bp.route("/auto-sync", methods=["POST"])
def auto_sync():
    """Quick one-click auto-sync using ffsubsync (fire-and-forget, no job polling needed).

    Body:
        file_path (str): subtitle file to sync — required
        video_path (str): video file for reference — required
        engine (str): "ffsubsync" (alass requires /video-sync with a reference)
    """
    data = request.get_json(force=True, silent=True) or {}
    subtitle_path = data.get("file_path", "").strip()
    video_path = data.get("video_path", "").strip()
    engine = data.get("engine", "ffsubsync")

    if engine != "ffsubsync":
        return jsonify(error="Use /video-sync with a reference for alass"), 400
    if not subtitle_path:
        return jsonify({"error": "file_path is required"}), 400
    if not video_path:
        return jsonify({"error": "video_path is required"}), 400

    from config import get_settings
    from security_utils import is_safe_path

    # Containment before existence (see start_sync).
    _s = get_settings()
    if not is_safe_path(subtitle_path, _s.media_path):
        return jsonify({"error": "file_path must be under the configured media_path"}), 403
    if not is_safe_path(video_path, _s.media_path):
        return jsonify({"error": "video_path must be under the configured media_path"}), 403
    if not os.path.exists(subtitle_path):
        return jsonify({"error": f"Subtitle file not found: {subtitle_path}"}), 404
    if not os.path.exists(video_path):
        return jsonify({"error": f"Video file not found: {video_path}"}), 404

    job_id = str(uuid.uuid4())
    _update_job(job_id, "queued")
    _submit_sync(
        current_app._get_current_object(),
        job_id,
        engine,
        subtitle_path,
        video_path,
        None,
        None,
    )

    return jsonify({"job_id": job_id, "status": "started"}), 202


_BULK_VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".ts"}


def _bulk_videos_from_sonarr(series_id: int | None, instance: str | None = None) -> list[str]:
    """Return Sonarr-managed video paths: one series, or the library of ``instance``.

    The library without a named instance is the one of every configured instance.
    """
    from sonarr_client import get_sonarr_client

    names = configured_instance_names(SERIES)
    if series_id is None and instance is None and len(names) > 1:
        return [path for name in names for path in _bulk_videos_from_sonarr(None, name)]
    client = get_sonarr_client(instance)
    if client is None:
        return []
    if series_id is not None:
        files = client.get_episode_files_by_series(int(series_id)) or {}
    else:
        files = {}
        for s in client.get_series() or []:
            files.update(client.get_episode_files_by_series(s.get("id", 0)) or {})
    return [fi.get("path") for fi in files.values() if fi.get("path")]


def _bulk_videos_from_radarr(instance: str | None = None) -> list[str]:
    """Return movie video paths with a file on disk, of ``instance`` or of every Radarr."""
    from radarr_client import get_radarr_client

    names = configured_instance_names(MOVIE)
    if instance is None and len(names) > 1:
        return [path for name in names for path in _bulk_videos_from_radarr(name)]
    client = get_radarr_client(instance)
    if client is None:
        return []
    out: list[str] = []
    for movie in client.get_movies() or []:
        if not movie.get("hasFile"):
            continue
        # Radarr's /movie endpoint inlines the movie file; older API versions
        # only carry the file id, so fall back to /moviefile lookup when the
        # path field is missing from the inlined record.
        movie_file = movie.get("movieFile") or {}
        path = movie_file.get("path")
        if not path and movie_file.get("id") and hasattr(client, "get_movie_file"):
            try:
                detail = client.get_movie_file(movie_file["id"]) or {}
                path = detail.get("path")
            except Exception:
                path = None
        if path:
            out.append(path)
    return out


def _bulk_videos_from_standalone(series_id: int | None = None) -> list[str]:
    """Video files of standalone series (one series, or all plus every
    standalone movie file), through the shared safe enumerator: a series
    folder or file outside its folder / the media folder is never walked or
    returned (`services/media_ids.py`)."""
    from db.repositories.standalone import StandaloneRepository
    from services.standalone_library import allowed_series_files, movie_path_in_watched_folder

    repo = StandaloneRepository()
    if series_id is not None:
        series = repo.get_standalone_series(int(series_id))
        series_rows = [series] if series else []
        movies = []
    else:
        series_rows = list(repo.get_all_standalone_series() or [])
        # Standalone movies are single files (no folder_path column).
        movies = [m.get("file_path") for m in repo.get_all_standalone_movies() or []]

    videos: list[str] = []
    for series in series_rows:
        videos += [
            fp
            for fp, _ in allowed_series_files(series)
            if os.path.splitext(fp)[1].lower() in _BULK_VIDEO_EXTENSIONS
        ]
    videos += [fp for fp in movies if fp and movie_path_in_watched_folder(fp)]
    return videos


@bp.route("/auto-sync/bulk", methods=["POST"])
def auto_sync_bulk():
    """Bulk auto-sync: queue ffsubsync jobs for every sidecar of every video in scope.

    Body:
        scope: one of "series" (with series_id), "library" (Sonarr only,
               legacy default), "radarr", "standalone", or "all"
        series_id: integer Sonarr series id, required when scope="series"
        engine: "ffsubsync" (alass requires a per-file reference)

    Unlike the previous implementation this queues a job per *sidecar*, not
    per video — a video with `.de.srt` + `.en.srt` queues two jobs, fixing
    the gap where bulk runs only synced whichever sidecar `scan_subtitle_sidecars`
    returned first.
    """
    data = request.get_json(force=True, silent=True) or {}
    scope = data.get("scope", "series")
    series_id = data.get("series_id")
    # Ids repeat across Sonarr instances: the series (or library) is this instance's.
    instance = validated_instance(SERIES, data.get("instance"))
    engine = data.get("engine", "ffsubsync")

    if engine != "ffsubsync":
        return jsonify(error="Use /video-sync with a reference for alass"), 400

    valid_scopes = {"series", "library", "radarr", "standalone", "all"}
    if scope not in valid_scopes:
        return jsonify({"error": f"scope must be one of {sorted(valid_scopes)}"}), 400
    if scope == "series" and series_id is None:
        return jsonify({"error": "scope='series' requires series_id"}), 400

    from config import get_settings, map_path
    from routes.subtitles import scan_subtitle_sidecars
    from security_utils import is_safe_path

    raw_paths: list[str] = []
    sources: dict[str, int] = {}

    from services.media_ids import resolve_series_ref
    from sonarr_client import get_sonarr_client

    # Standalone mode (no Sonarr): "series" and "library" — the only scopes
    # the Library page sends — mean the standalone library. A negative
    # series id is a standalone series whatever is configured; a positive one
    # without Sonarr is a legacy standalone id (same rule as the series detail).
    standalone_mode = get_sonarr_client() is None

    if scope == "series":
        try:
            series_ref = resolve_series_ref(int(series_id))
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "series_id must be an integer"}), 400
        if series_ref.is_standalone:
            series_paths = _bulk_videos_from_standalone(series_ref.id)
            sources["standalone"] = len(series_paths)
        else:
            with outages_raise():
                series_paths = _bulk_videos_from_sonarr(series_id, instance)
            sources["sonarr"] = len(series_paths)
        raw_paths.extend(series_paths)
    if scope in ("library", "all"):
        sonarr_paths = _bulk_videos_from_sonarr(None, instance)
        raw_paths.extend(sonarr_paths)
        sources["sonarr"] = len(sonarr_paths)
    if scope == "library" and standalone_mode:
        standalone_paths = _bulk_videos_from_standalone()
        raw_paths.extend(standalone_paths)
        sources["standalone"] = len(standalone_paths)
    if scope in ("radarr", "all"):
        radarr_paths = _bulk_videos_from_radarr()
        raw_paths.extend(radarr_paths)
        sources["radarr"] = len(radarr_paths)
    if scope in ("standalone", "all"):
        standalone_paths = _bulk_videos_from_standalone()
        raw_paths.extend(standalone_paths)
        sources["standalone"] = len(standalone_paths)

    media_path = get_settings().media_path
    jobs: list[tuple[str, str]] = []
    skipped: dict[str, int] = {"unsafe_path": 0, "missing_file": 0, "no_sidecar": 0}
    seen_subs: set[str] = set()

    from db.quality import user_modified_paths
    from subtitle_filename import parse_subtitle_filename

    protected = user_modified_paths()
    for raw in raw_paths:
        video_path = map_path(raw)
        if not is_safe_path(video_path, media_path):
            skipped["unsafe_path"] += 1
            continue
        if not os.path.exists(video_path):
            skipped["missing_file"] += 1
            continue
        sidecars = scan_subtitle_sidecars(video_path)
        if not sidecars:
            skipped["no_sidecar"] += 1
            continue
        for entry in sidecars:
            subtitle_path = entry.get("path")
            if not subtitle_path or subtitle_path in seen_subs:
                continue
            parsed = parse_subtitle_filename(subtitle_path)
            if (
                entry.get("combined")
                or entry.get("modifier") in {"sign", "signs", "song", "forced"}
                or (parsed and set(parsed.modifiers) & {"sign", "signs", "song", "forced", "bak"})
                or os.path.islink(subtitle_path)
                or subtitle_path in protected
            ):
                skipped["protected"] = skipped.get("protected", 0) + 1
                continue
            if not is_safe_path(subtitle_path, media_path):
                continue
            seen_subs.add(subtitle_path)
            jobs.append((subtitle_path, video_path))

    # Set the final count before any workers can finish.
    queued = len(jobs)
    batch_id = str(uuid.uuid4())
    with _jobs_lock:
        _jobs[batch_id] = {
            "status": "running" if queued else "completed",
            "result": {"total": queued, "completed": 0, "failed": 0},
        }
    for subtitle_path, video_path in jobs:
        job_id = str(uuid.uuid4())
        with _jobs_lock:
            _batch_for[job_id] = batch_id
        _update_job(job_id, "queued")
        try:
            _submit_sync(
                current_app._get_current_object(),
                job_id,
                engine,
                subtitle_path,
                video_path,
                None,
                None,
            )
        except RuntimeError:
            _update_job(job_id, "failed", error="failed")

    return jsonify(
        {
            "job_id": batch_id,
            "queued": queued,
            # The Library page reads status/total_items (AutoSyncBulkResult).
            "status": "started",
            "total_items": queued,
            "engine": engine,
            "scope": scope,
            "videos_considered": sources,
            "skipped": skipped,
        }
    ), 202


@bp.route("/video-sync/<job_id>", methods=["GET"])
def sync_status(job_id: str):
    """Return the status of a previously started sync job."""
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        return jsonify({"error": "Job not found"}), 404
    return jsonify({"job_id": job_id, **job})


@bp.route("/video-sync/install/<engine>", methods=["POST"])
def install_engine(engine: str):
    """Install a sync engine (ffsubsync or alass)."""
    if engine not in ("ffsubsync", "alass"):
        return jsonify({"error": f"Unknown engine: {engine!r}"}), 400
    try:
        from services.video_sync import install_engine as _install

        result = _install(engine)
        return jsonify(result)
    except Exception:
        logger.exception("Engine install failed: %s", engine)
        return jsonify({"success": False, "error": "Internal server error"}), 500
