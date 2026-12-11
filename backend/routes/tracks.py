"""Tracks routes."""

import logging
import os
import re
import tempfile

from flask import Blueprint, current_app, jsonify, request

from ass_utils import extract_subtitle_stream, get_media_streams
from config import map_path
from events import emit_event
from remux import RemuxError, remove_subtitle_streams
from routes._instance import SERIES, request_instance
from services.action_log import record_action
from services.action_log_undo import remux_bak_undo
from services.background_tasks import submit_background

bp = Blueprint("tracks", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)
_CODEC_EXT = {
    "ass": "ass",
    "ssa": "ass",
    "srt": "srt",
    "subrip": "srt",
    "webvtt": "vtt",
    "mov_text": "srt",
    "microdvd": "srt",
    "text": "srt",
}

# ISO 639 language tag — 2/3 letter primary, optional region/script subtag
# (e.g. "de", "eng", "pt-BR", "zh-Hant"). Anything outside this shape is
# rejected to prevent path-traversal via crafted language strings (the
# language is interpolated into the sidecar output path).
_LANG_RE = re.compile(r"^[a-zA-Z]{2,3}(-[A-Za-z]{2,4})?$")
_LANG_FALLBACK = "und"


def _safe_language(raw: object) -> str:
    """Return raw if it matches ISO-639 shape, else 'und'.

    Defends against attacker-controlled values like '../../etc/passwd'
    being baked into output_path = base + '.' + language + '.' + ext.
    """
    if not raw or not isinstance(raw, str):
        return _LANG_FALLBACK
    raw = raw.strip()
    if not raw or not _LANG_RE.match(raw):
        return _LANG_FALLBACK
    return raw


def _track_sidecar_path(video_path: str, language: str, ext: str) -> str:
    """Sidecar path for an extracted track, named with the canonical language code.

    The container tag is ISO 639-2 ("ger"); the rest of Sublarr — and the
    automatic extractor since e9ef92d5 — names sidecars "de". Both routes here
    still spliced the raw tag in and grew ``.ger.srt`` next to ``.de.srt``.
    """
    from config_language_data import normalize_language_code

    base, _ = os.path.splitext(video_path)
    return f"{base}.{normalize_language_code(language) or language}.{ext}"


def _existing_track_sidecar(video_path: str, language: str, ext: str) -> str | None:
    """The sidecar this track already has on disk, under any code of its language.

    Checking only the canonical and the requested code missed a third spelling
    (``.deu.srt`` for a ``ger`` track) and extracted the same track again.
    """
    import glob as _glob

    from config_language_data import normalize_language_code

    base, _ = os.path.splitext(video_path)
    wanted = normalize_language_code(language) or language.lower()
    for candidate in sorted(_glob.glob(f"{_glob.escape(base)}.*.{ext}")):
        tokens = candidate[len(base) + 1 : -len(ext) - 1].split(".")
        if len(tokens) == 1 and (normalize_language_code(tokens[0]) or tokens[0]) == wanted:
            return candidate
    return None


def _get_video_path(ep_id):
    # Resolves in both Sonarr and standalone modes (standalone episodes are
    # wanted_items rows keyed by id). See services.episode_video_path.
    from services.episode_video_path import resolve_episode_video_path

    return resolve_episode_video_path(ep_id, request_instance(SERIES))


def _normalise_stream(stream, stream_index, type_index):
    tags = stream.get("tags") or {}
    codec = (stream.get("codec_name") or "").lower()
    disposition = stream.get("disposition") or {}
    return {
        "index": stream_index,
        "sub_index": type_index,
        "codec_type": stream.get("codec_type", ""),
        "codec": codec,
        "language": tags.get("language") or tags.get("lang") or "",
        "title": tags.get("title") or tags.get("handler_name") or "",
        "forced": bool(disposition.get("forced")),
        "default": bool(disposition.get("default")),
    }


def _build_track_list(streams):
    tracks, subtitle_index, audio_index, seen_indices = [], 0, 0, set()
    for raw_index, stream in enumerate(streams):
        codec_type = (stream.get("codec_type") or "").lower()
        if codec_type not in ("audio", "subtitle"):
            continue
        abs_index = stream.get("index", raw_index)
        if abs_index in seen_indices:
            abs_index = raw_index
        seen_indices.add(abs_index)
        if codec_type == "subtitle":
            track = _normalise_stream(stream, abs_index, subtitle_index)
            subtitle_index += 1
        else:
            track = _normalise_stream(stream, abs_index, audio_index)
            audio_index += 1
        tracks.append(track)
    return tracks


def _find_track(tracks, index):
    for t in tracks:
        if t["index"] == index:
            return t
    return None


@bp.route("/library/episodes/<int(signed=True):ep_id>/tracks", methods=["GET"])
def list_tracks(ep_id):
    """Return all audio and subtitle tracks embedded in the episode video file."""
    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        logger.warning("Video file not found on disk: %s", video_path)
        return jsonify({"error": "Video file not found on disk"}), 404
    try:
        probe = get_media_streams(video_path)
    except RuntimeError as exc:
        logger.exception("Stream probe failed for ep %d (%s): %s", ep_id, video_path, exc)
        return jsonify({"error": "Failed to probe video file"}), 500
    except Exception:
        logger.exception("Unexpected error probing ep %d", ep_id)
        return jsonify({"error": "Internal server error"}), 500
    raw_streams = probe.get("streams", [])
    tracks = _build_track_list(raw_streams)
    return jsonify({"tracks": tracks, "video_path": video_path}), 200


@bp.route("/library/episodes/<int(signed=True):ep_id>/tracks/<int:index>/extract", methods=["POST"])
def extract_track(ep_id, index):
    """Extract a subtitle track as a sidecar file. Audio tracks return 400."""
    body = request.get_json(force=True, silent=True) or {}
    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        logger.warning("Video file not found on disk: %s", video_path)
        return jsonify({"error": "Video file not found on disk"}), 404
    try:
        probe = get_media_streams(video_path)
    except RuntimeError as exc:
        logger.exception("Failed to probe video file: %s", exc)
        return jsonify({"error": "Failed to probe video file"}), 500
    except Exception:
        return jsonify({"error": "Internal server error"}), 500
    tracks = _build_track_list(probe.get("streams", []))
    track = _find_track(tracks, index)
    if track is None:
        return jsonify({"error": "Track index " + str(index) + " not found"}), 404
    if track["codec_type"] != "subtitle":
        return jsonify({"error": "Only subtitle tracks can be extracted"}), 400
    from config_language_data import normalize_language_code

    language = _safe_language(body.get("language") or track["language"])
    language = normalize_language_code(language) or language
    ext = _CODEC_EXT.get(track["codec"], "ass")
    output_path = _track_sidecar_path(video_path, language, ext)
    # Defence-in-depth: even with the language regex, ensure the resolved
    # output path stays inside the same directory as the source video. This
    # also catches a video_path that itself escapes media_path via symlink.
    if os.path.realpath(os.path.dirname(output_path)) != os.path.realpath(
        os.path.dirname(video_path)
    ):
        return jsonify({"error": "Output path resolved outside video directory"}), 403
    stream_info = {"sub_index": track["sub_index"], "format": ext}
    try:
        extract_subtitle_stream(video_path, stream_info, output_path)
    except RuntimeError as exc:
        logger.exception("Extraction failed: %s", exc)
        return jsonify({"error": "Extraction failed"}), 500
    except Exception:
        return jsonify({"error": "Internal server error"}), 500
    # A new sidecar beside an untouched video: nothing to restore.
    record_action(
        "extracted",
        file_path=output_path,
        episode_id=ep_id if ep_id > 0 else None,
        language=language,
        params={"extracted_count": 1},
        details={"video_path": video_path, "track": index},
    )
    # Same finish as an automatic extraction or a download (#61 A24).
    from services.processing_pipeline import process_new_sidecar

    process_new_sidecar(output_path)
    return jsonify(
        {"output_path": output_path, "language": language, "format": ext, "track": track}
    ), 200


@bp.route(
    "/library/episodes/<int(signed=True):ep_id>/tracks/<int:index>/use-as-source", methods=["POST"]
)
def use_track_as_source(ep_id, index):
    """Extract subtitle track content to a tempfile, read it inline. Audio tracks return 400."""
    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        logger.warning("Video file not found on disk: %s", video_path)
        return jsonify({"error": "Video file not found on disk"}), 404
    try:
        probe = get_media_streams(video_path)
    except RuntimeError as exc:
        logger.exception("Failed to probe video file: %s", exc)
        return jsonify({"error": "Failed to probe video file"}), 500
    except Exception:
        return jsonify({"error": "Internal server error"}), 500
    tracks = _build_track_list(probe.get("streams", []))
    track = _find_track(tracks, index)
    if track is None:
        return jsonify({"error": "Track index " + str(index) + " not found"}), 404
    if track["codec_type"] != "subtitle":
        return jsonify({"error": "Only subtitle tracks can be used as source"}), 400
    ext = _CODEC_EXT.get(track["codec"], "ass")
    language = _safe_language(track["language"])
    stream_info = {"sub_index": track["sub_index"], "format": ext}
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix="." + ext)
        os.close(fd)
        extract_subtitle_stream(video_path, stream_info, tmp_path)
        with open(tmp_path, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        if ext in ("srt", "vtt"):
            try:
                from services.subtitle_health.fixers.repair_escapes import repair_text

                content = repair_text(content, codec=ext)
            except Exception:
                logger.debug("subtitle_health: extract repair skipped", exc_info=True)
    except RuntimeError as exc:
        logger.exception("Extraction failed: %s", exc)
        return jsonify({"error": "Extraction failed"}), 500
    except OSError as exc:
        logger.exception("File I/O error: %s", exc)
        return jsonify({"error": "File I/O error"}), 500
    except Exception:
        return jsonify({"error": "Internal server error"}), 500
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                logger.warning("Could not remove tempfile %s: %s", tmp_path, exc)
    return jsonify(
        {"content": content, "format": ext, "language": language, "title": track.get("title", "")}
    ), 200


@bp.route("/library/episodes/<int(signed=True):ep_id>/dubtitle/detect", methods=["POST"])
def detect_episode_dubtitle(ep_id):
    """Identify the dubtitle among the file's embedded English subtitle tracks.

    Read-only: extracts streams to tempfiles and samples audio, never writes
    to the library. Tier-1 (heuristics) always runs; Tier-2 (Whisper audio
    match) runs only when several full-text English tracks remain ambiguous
    and ``run_tier2`` is true. The response suggests a dubtitle but applies
    nothing — extract/strip/set-default stay explicit user actions.
    ---
    post:
      tags:
        - Library
      summary: Detect dubtitle for episode
      description: >
        Identifies the dubtitle among the file's embedded English subtitle tracks.
        Tier-1 heuristics always run; Tier-2 Whisper audio-match runs only when
        multiple full-text English tracks remain ambiguous and run_tier2 is true.
        Read-only — never writes to the library. Persists the result for the
        cached GET endpoint.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: ep_id
          required: true
          schema:
            type: integer
          description: Sonarr episode ID
      requestBody:
        required: false
        content:
          application/json:
            schema:
              type: object
              properties:
                run_tier2:
                  type: boolean
                  default: true
                  description: >
                    Run Tier-2 Whisper audio-match when Tier-1 leaves multiple
                    full-text English tracks ambiguous.
                min_score:
                  type: number
                  minimum: 0
                  maximum: 1
                  description: >
                    Tier-2 acceptance threshold (0–1); falls back to the
                    dubtitle_min_score config value when omitted.
      responses:
        200:
          description: Detection result with scored candidates
          content:
            application/json:
              schema:
                type: object
                properties:
                  video_path:
                    type: string
                  cached:
                    type: boolean
                    description: Always false for the detect endpoint
                  dubtitle_sub_index:
                    type: integer
                    nullable: true
                    description: Sub-stream index of the detected dubtitle, or null if undetermined
                  method:
                    type: string
                    enum: [tier1, tier2, none]
                    description: Which detection tier produced the result
                  tier2_ran:
                    type: boolean
                    description: Whether Tier-2 Whisper audio-match was executed
                  min_score:
                    type: number
                    description: Tier-2 threshold used for this run
                  margin:
                    type: number
                    nullable: true
                    description: Gap between the best and runner-up Tier-2 audio scores
                  runner_up_score:
                    type: number
                    nullable: true
                    description: Audio-match score of the second-best candidate
                  message:
                    type: string
                    description: Human-readable explanation of the detection outcome
                  whisper_fallback_available:
                    type: boolean
                    description: Whether a Whisper full-transcription pass could still help
                  candidates:
                    type: array
                    description: All English subtitle tracks that were evaluated
                    items:
                      type: object
                      properties:
                        sub_index:
                          type: integer
                        stream_index:
                          type: integer
                          nullable: true
                        language:
                          type: string
                        title:
                          type: string
                        format:
                          type: string
                        is_sdh:
                          type: boolean
                        subtype:
                          type: string
                        cue_count:
                          type: integer
                        cue_density:
                          type: number
                        avg_cps:
                          type: number
                        overlap_ratio:
                          type: number
                        tier1_label:
                          type: string
                        audio_score:
                          type: number
                          nullable: true
                        is_dubtitle:
                          type: boolean
                        reason:
                          type: string
        400:
          description: min_score is not a number
        404:
          description: Episode has no video file or video file not found on disk
        500:
          description: Dubtitle detection failed
    """
    from services.dubtitle import detect_dubtitle, result_to_dict, store_detection

    body = request.get_json(silent=True) or {}
    run_tier2 = bool(body.get("run_tier2", True))
    min_score = body.get("min_score")
    if min_score is not None:
        try:
            min_score = float(min_score)
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "min_score must be a number"}), 400

    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        logger.warning("Video file not found on disk: %s", video_path)
        return jsonify({"error": "Video file not found on disk"}), 404

    try:
        result = detect_dubtitle(video_path, min_score=min_score, run_tier2=run_tier2)
    except Exception:
        logger.exception("Dubtitle detection failed for ep %d", ep_id)
        return jsonify({"error": "Dubtitle detection failed"}), 500

    payload = result_to_dict(result)
    # Persist so the UI can re-render the flag without re-detecting, and a
    # later sweep skips this file at the same mtime.
    store_detection(video_path, payload)
    return jsonify({"video_path": video_path, "cached": False, **payload}), 200


@bp.route("/library/episodes/<int(signed=True):ep_id>/dubtitle", methods=["GET"])
def get_episode_dubtitle(ep_id):
    """Return the cached dubtitle-detection result for an episode, if any.

    Lets the track panel show the dubtitle flag on load without re-running
    detection. 200 with the cached payload when present (and still fresh for
    the file's mtime), 204 when nothing has been detected/cached yet.
    ---
    get:
      tags:
        - Library
      summary: Get cached dubtitle detection
      description: >
        Returns the stored dubtitle-detection result for an episode without
        re-running detection. Returns 204 when no result is cached or the
        cached entry is stale relative to the current file mtime.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: ep_id
          required: true
          schema:
            type: integer
          description: Sonarr episode ID
      responses:
        200:
          description: Cached detection result (same shape as the detect endpoint)
          content:
            application/json:
              schema:
                type: object
                properties:
                  video_path:
                    type: string
                  cached:
                    type: boolean
                    description: Always true for the cached GET endpoint
                  dubtitle_sub_index:
                    type: integer
                    nullable: true
                  method:
                    type: string
                    enum: [tier1, tier2, none]
                  tier2_ran:
                    type: boolean
                  min_score:
                    type: number
                  margin:
                    type: number
                    nullable: true
                  runner_up_score:
                    type: number
                    nullable: true
                  message:
                    type: string
                  whisper_fallback_available:
                    type: boolean
                  candidates:
                    type: array
                    items:
                      type: object
        204:
          description: No cached detection result available for this episode
        404:
          description: Episode has no video file or Sonarr is not configured
    """
    from services.dubtitle import get_cached_detection

    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    cached = get_cached_detection(video_path)
    if cached is None:
        return "", 204
    return jsonify({"video_path": video_path, "cached": True, **cached}), 200


@bp.route("/library/episodes/<int(signed=True):ep_id>/health/scan", methods=["POST"])
def scan_episode_health(ep_id):
    """Read-only subtitle-health scan for one episode.

    Inspects embedded subtitle tracks (raw, via -c:s copy) and sidecar files,
    runs the registered checkers, and returns the findings. Writes nothing.
    """
    from services.subtitle_health import scan_episode
    from services.subtitle_health.episode_inputs import episode_sidecars

    video_path = _get_video_path(ep_id)
    if not video_path:
        return jsonify({"error": "Episode has no video file or Sonarr is not configured"}), 404
    if not os.path.exists(video_path):
        return jsonify({"error": "Video file not found on disk"}), 404

    try:
        result = scan_episode(
            episode_id=ep_id,
            video_path=video_path,
            sidecars=episode_sidecars(video_path),
            instance=request_instance(SERIES),
        )
    except Exception:
        logger.exception("subtitle_health: scan failed for ep %d", ep_id)
        return jsonify({"error": "Subtitle health scan failed"}), 500

    return jsonify(result.to_dict()), 200


@bp.route("/library/series/<int(signed=True):series_id>/health/scan", methods=["POST"])
def scan_series_health(series_id):
    """Kick off a background subtitle-health scan for a whole series.

    Returns 202 immediately; progress is emitted via the
    ``subtitle_health_progress`` SocketIO event and the final summary via
    ``subtitle_health_complete``.
    """
    from services.subtitle_health.series_scan import run_series_scan

    # The pool thread has no Flask context; a standalone series is looked up
    # in the database before its episodes are scanned.
    app = current_app._get_current_object()
    instance = request_instance(SERIES)  # resolved here: the pool thread has no request

    def _job():
        with app.app_context():
            summary = run_series_scan(series_id, instance)
            # The per-episode rows carry file paths and are already persisted
            # as findings; the event (WebSocket, hooks, webhooks) gets the totals.
            totals = {k: v for k, v in summary.items() if k != "episodes"}
            emit_event("subtitle_health_complete", totals)

    submit_background(_job)
    return jsonify({"status": "started", "series_id": series_id}), 202


@bp.route("/library/episodes/<int(signed=True):ep_id>/health/fix", methods=["POST"])
def fix_episode_health(ep_id):
    """Apply one fix action against a persisted finding."""
    from security_utils import is_safe_path
    from services.subtitle_health.apply import apply_fix
    from services.subtitle_health.store import get_finding

    body = request.get_json(silent=True) or {}
    finding_id = body.get("finding_id")
    action = body.get("action")
    if not finding_id or not action:
        return jsonify({"error": "finding_id and action are required"}), 400

    instance = request_instance(SERIES)
    finding = get_finding(finding_id, instance=instance)
    if not finding:
        return jsonify({"error": "finding not found"}), 404
    from config import get_settings

    if not is_safe_path(finding["target_path"], getattr(get_settings(), "media_path", "/media")):
        return jsonify({"error": "unsafe target path"}), 400

    result = apply_fix(finding_id, action, body.get("opts"), instance=instance)
    code = 200 if result.get("changed") else 409
    return jsonify(result), code


@bp.route("/subtitle-health/fixes/<int:fix_id>/rollback", methods=["POST"])
def rollback_health_fix(fix_id):
    """Undo a previously applied fix from its manifest."""
    from services.subtitle_health.fixers.rollback import apply as rollback_apply

    result = rollback_apply(fix_id)
    return jsonify(result), (200 if result.get("restored") else 409)


@bp.route("/subtitle-health/findings/<int:finding_id>/dismiss", methods=["POST"])
def dismiss_health_finding(finding_id):
    """Mark a finding as user-dismissed (e.g. an accepted timing/CPS warning)."""
    from services.subtitle_health.store import dismiss_finding

    ok = dismiss_finding(finding_id, instance=request_instance(SERIES))
    return jsonify({"dismissed": ok}), (200 if ok else 404)


@bp.route("/subtitle-health/report", methods=["GET"])
def subtitle_health_report():
    """Aggregated open-findings report across the library."""
    from services.subtitle_health.store import report_summary

    return jsonify(report_summary()), 200


def _cleanup_series_sidecars(episode_files: dict, keep_langs: set, keep_format: str) -> int:
    """Remove sidecar subtitle files that are not in keep_langs after batch-extract.

    Args:
        episode_files: dict of episode_id -> {path: ...} from Sonarr
        keep_langs: set of ISO-639-1 language codes to keep (e.g. {"de", "en"})
        keep_format: "ass" | "srt" | "any" — if "ass", delete SRT when ASS exists for same lang

    Returns:
        Number of files moved to the trash.
    """
    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code
    from routes.subtitles import scan_subtitle_sidecars  # noqa: I001
    from services.cleanup_executors import _trash_path

    # Sidecar tags come straight from filenames (often 3-letter: "eng",
    # "ger") while the setting documents 2-letter codes ("de,en") — both
    # sides MUST be canonicalised or the comparison deletes everything the
    # batch extract just produced, target language included.
    keep_normalised = {normalize_language_code(code) for code in keep_langs if code}
    keep_normalised.discard("")
    if not keep_normalised:
        return 0

    deleted = 0

    def _trash(path: str, reason: str) -> int:
        # Recoverable trash, never a hard delete — this cleanup runs
        # automatically after batch-extract and used to os.unlink files
        # (including the target language, via the eng-vs-en mismatch).
        if _trash_path(path):
            logger.debug("[auto-cleanup] trashed %s (%s)", path, reason)
            return 1
        logger.warning("[auto-cleanup] could not trash %s", path)
        return 0

    for file_info in episode_files.values():
        raw_path = file_info.get("path")
        if not raw_path:
            continue
        video_path = map_path(raw_path)
        if not os.path.exists(video_path):
            continue

        sidecars = scan_subtitle_sidecars(video_path)

        # Build a set of (lang, format) for existing sidecars to support prefer-ass logic
        existing = {(s["language"], s["format"]): s["path"] for s in sidecars}

        for sidecar in sidecars:
            lang = sidecar["language"]
            fmt = sidecar["format"]
            path = sidecar["path"]

            # Combined/bilingual artefacts (Show.de-en.combined.ass) are
            # deliberately produced by combine_service — never cleanup fodder.
            if sidecar.get("combined"):
                continue

            normalised = normalize_language_code(lang)

            # Trash if language not in keep list. Unknown/und tags are kept —
            # cannot prove they are disposable.
            if normalised not in keep_normalised:
                if (lang or "").lower() in _REVERSE_LANGUAGE_TAGS:
                    deleted += _trash(path, "not in keep_languages")
                continue

            # Prefer-ASS: trash SRT when ASS exists for same language
            if keep_format == "ass" and fmt == "srt":
                if (lang, "ass") in existing:
                    deleted += _trash(path, "SRT redundant, ASS exists")

    return deleted


@bp.route("/library/series/<int(signed=True):series_id>/batch-extract-tracks", methods=["POST"])
def batch_extract_series_tracks(series_id):
    """Extract all embedded subtitle tracks from every episode file in a series.

    Runs in background. Returns 202 immediately. Skips files where the output
    subtitle already exists on disk. Per-track errors do not abort the batch.
    """
    app = current_app._get_current_object()
    # The request is gone once the background thread runs: read the instance now.
    instance = request_instance(SERIES)

    def _run(app):
        from services.media_ids import resolve_series_ref
        from sonarr_client import get_sonarr_client

        with app.app_context():
            ref = resolve_series_ref(series_id)
            client = None if ref.is_standalone else get_sonarr_client(instance)

            # Collect video file paths — from Sonarr or standalone DB
            if client is not None:
                try:
                    episode_files = client.get_episode_files_by_series(series_id)
                except Exception as exc:
                    logger.error(
                        "[batch-extract-tracks] Sonarr error for series %d: %s", series_id, exc
                    )
                    emit_event(
                        "batch_extract_completed",
                        {
                            "series_id": series_id,
                            "total": 0,
                            "succeeded": 0,
                            "failed": 0,
                            "skipped": 0,
                        },
                    )
                    return
                video_paths = (
                    [
                        map_path(fi.get("path", ""))
                        for fi in episode_files.values()
                        if fi.get("path")
                    ]
                    if episode_files
                    else []
                )
            else:
                # Standalone: every episode file in the series folder (not
                # just the wanted_items rows, which lack satisfied episodes).
                from routes.library.series import standalone_series_video_paths

                video_paths = standalone_series_video_paths(ref.id) or []
                logger.info(
                    "[batch-extract-tracks] standalone mode: %d files for series %d",
                    len(video_paths),
                    series_id,
                )

            if not video_paths:
                logger.info("[batch-extract-tracks] no files found for series %d", series_id)
                emit_event(
                    "batch_extract_completed",
                    {"series_id": series_id, "total": 0, "succeeded": 0, "failed": 0, "skipped": 0},
                )
                return

            succeeded = 0
            failed = 0
            skipped = 0

            total_files = len(video_paths)

            # Create an activity job so the extraction is visible on the Activity page
            _job_id = None
            try:
                from db.jobs import create_job, update_job as _update_job  # noqa: I001

                _series_title = f"Serie {series_id}"
                try:
                    if client is not None:
                        _series_info = client.get_series_by_id(series_id)
                        if isinstance(_series_info, dict) and _series_info.get("title"):
                            _series_title = _series_info["title"]
                except Exception as exc:
                    logger.debug(
                        "Could not fetch series title for job display (series %s): %s",
                        series_id,
                        exc,
                    )

                _job = create_job(
                    f"batch-extract: {_series_title} ({total_files} Dateien)",
                )
                _job_id = _job["id"]
                _update_job(_job_id, "running")
            except Exception:
                logger.debug("[batch-extract-tracks] could not create activity job")

            for file_idx, video_path in enumerate(video_paths):
                fname = os.path.basename(video_path)
                if not os.path.exists(video_path):
                    logger.debug("[batch-extract-tracks] file not found: %s", video_path)
                    skipped += 1
                    emit_event(
                        "batch_extract_progress",
                        {
                            "series_id": series_id,
                            "current": file_idx + 1,
                            "total": total_files,
                            "filename": fname,
                            "status": "skipped",
                        },
                    )
                    continue

                try:
                    probe = get_media_streams(video_path)
                except Exception as exc:
                    logger.warning(
                        "[batch-extract-tracks] probe failed for %s: %s", video_path, exc
                    )
                    failed += 1
                    emit_event(
                        "batch_extract_progress",
                        {
                            "series_id": series_id,
                            "current": file_idx + 1,
                            "total": total_files,
                            "filename": fname,
                            "status": "failed",
                        },
                    )
                    continue

                tracks = _build_track_list(probe.get("streams", []))
                subtitle_tracks = [t for t in tracks if t["codec_type"] == "subtitle"]

                file_extracted = 0
                extracted_streams: list[tuple[int, int]] = []  # (global_index, sub_index)
                for track in subtitle_tracks:
                    # MKV "language" tag is container-controlled; sanitise the
                    # same way as the single-track route to stop a crafted
                    # tag from steering the sidecar write outside the video
                    # directory.
                    lang = _safe_language(track["language"])
                    ext = _CODEC_EXT.get(track["codec"], "ass")
                    output_path = _track_sidecar_path(video_path, lang, ext)

                    if os.path.realpath(os.path.dirname(output_path)) != os.path.realpath(
                        os.path.dirname(video_path)
                    ):
                        logger.warning(
                            "[batch-extract-tracks] refusing to extract: %s lands outside %s",
                            output_path,
                            os.path.dirname(video_path),
                        )
                        skipped += 1
                        continue

                    # Also under the raw-tag name older builds wrote: extracting
                    # again would put the same track on disk twice.
                    if _existing_track_sidecar(video_path, lang, ext):
                        skipped += 1
                        continue

                    stream_info = {"sub_index": track["sub_index"], "format": ext}
                    try:
                        extract_subtitle_stream(video_path, stream_info, output_path)
                        sidecar_size = (
                            os.path.getsize(output_path) if os.path.exists(output_path) else 0
                        )
                        if sidecar_size < 10:
                            logger.warning(
                                "[batch-extract-tracks] sidecar %s is empty (%d bytes) — skipping removal for track %d",
                                output_path,
                                sidecar_size,
                                track["index"],
                            )
                            try:
                                os.unlink(output_path)
                            except OSError:
                                pass
                            failed += 1
                        else:
                            logger.debug(
                                "[batch-extract-tracks] extracted %s (%d bytes, track %d)",
                                output_path,
                                sidecar_size,
                                track["index"],
                            )
                            succeeded += 1
                            file_extracted += 1
                            extracted_streams.append((track["index"], track["sub_index"]))
                    except Exception as exc:
                        logger.warning(
                            "[batch-extract-tracks] extract failed (%s track %d): %s",
                            video_path,
                            track["index"],
                            exc,
                        )
                        failed += 1

                # Remove all successfully-extracted subtitle streams from the container
                if extracted_streams:
                    bak = None
                    try:
                        bak = remove_subtitle_streams(video_path, extracted_streams)
                        logger.info(
                            "[batch-extract-tracks] removed %d stream(s) from %s (backup: %s)",
                            len(extracted_streams),
                            video_path,
                            bak,
                        )
                    except RemuxError as exc:
                        logger.warning(
                            "[batch-extract-tracks] could not remove streams from %s: %s",
                            video_path,
                            exc,
                        )
                    # One row per video: its tracks became sidecars and, when
                    # the strip worked, the container backup undoes the strip.
                    record_action(
                        "extracted",
                        file_path=video_path,
                        params={
                            "extracted_count": len(extracted_streams),
                            "stripped": bak is not None,
                        },
                        details={"series_id": series_id},
                        **remux_bak_undo(bak),
                    )

                emit_event(
                    "batch_extract_progress",
                    {
                        "series_id": series_id,
                        "current": file_idx + 1,
                        "total": total_files,
                        "filename": fname,
                        "status": "ok" if file_extracted > 0 else "skipped",
                    },
                )

            logger.info(
                "[batch-extract-tracks] series %d done — %d extracted, %d failed, %d skipped",
                series_id,
                succeeded,
                failed,
                skipped,
            )

            emit_event(
                "batch_extract_completed",
                {
                    "series_id": series_id,
                    "total": total_files,
                    "succeeded": succeeded,
                    "failed": failed,
                    "skipped": skipped,
                },
            )

            # Finalize the activity job
            if _job_id:
                try:
                    _final_status = "failed" if succeeded == 0 and failed > 0 else "completed"
                    _update_job(
                        _job_id,
                        _final_status,
                        result={
                            "stats": {
                                "succeeded": succeeded,
                                "failed": failed,
                                "skipped": skipped,
                                "total": total_files,
                            }
                        },
                    )
                except Exception:
                    logger.debug("[batch-extract-tracks] could not finalize activity job")

            # Auto-cleanup: remove extra-language sidecars if configured
            from config import get_settings as _get_settings

            _settings = _get_settings()
            if getattr(_settings, "auto_cleanup_after_extract", False):
                _keep_raw = getattr(_settings, "auto_cleanup_keep_languages", "").strip()
                if _keep_raw:
                    _keep_langs = {l.strip() for l in _keep_raw.split(",") if l.strip()}
                    _keep_fmt = getattr(_settings, "auto_cleanup_keep_formats", "any").lower()
                    # _cleanup_series_sidecars expects {id: {path: ...}} — build from video_paths
                    _pseudo_files = {i: {"path": p} for i, p in enumerate(video_paths)}
                    _cleaned = _cleanup_series_sidecars(_pseudo_files, _keep_langs, _keep_fmt)
                    if _cleaned:
                        # The flat trash has no manifest the trash page could
                        # restore from: recorded without undo.
                        record_action(
                            "trashed",
                            summary_key="auto_cleanup_trashed",
                            file_path=video_paths[0] if video_paths else None,
                            params={"count": _cleaned},
                            details={"series_id": series_id, "keep_languages": sorted(_keep_langs)},
                        )
                    logger.info(
                        "[batch-extract-tracks] auto-cleanup: removed %d sidecar(s)", _cleaned
                    )

    submit_background(_run, app)
    return jsonify({"status": "started", "series_id": series_id}), 202
