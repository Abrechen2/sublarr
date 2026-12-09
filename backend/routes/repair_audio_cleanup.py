"""Audio-track cleanup API — take the audio tracks of unwanted languages out of videos.

GET  /api/v1/repair/audio-cleanup         — preview: the plan for a page of videos (changes nothing)
POST /api/v1/repair/audio-cleanup/run     — run it in the background (dry run unless told otherwise)
GET  /api/v1/repair/audio-cleanup/status  — progress of the running or last run
POST /api/v1/repair/audio-cleanup/cancel  — stop after the current video
"""

import logging

from flask import Blueprint, current_app, jsonify, request

from routes.repair_stream_sweep import (
    PREVIEW_DEFAULT_VIDEOS,
    PREVIEW_MAX_VIDEOS,
    RUN_DEFAULT_LIMIT,
    _flag,
    _scope_from,
)

logger = logging.getLogger(__name__)

bp = Blueprint("repair_audio_cleanup", __name__, url_prefix="/api/v1/repair/audio-cleanup")


def _settings() -> dict:
    from config import get_settings
    from services import audio_cleanup

    return {
        "allow_remove": bool(getattr(get_settings(), "audio_cleanup_allow_remove", False)),
        "keep_languages": sorted(audio_cleanup.keep_languages()),
    }


@bp.route("", methods=["GET"])
def preview():
    """Plan for one page of videos. Probes only that page; writes nothing.
    ---
    get:
      summary: Preview the audio-track cleanup
      parameters:
        - {in: query, name: scope, schema: {type: string, enum: [all, series, video]}}
        - {in: query, name: series_id, schema: {type: integer}}
        - {in: query, name: instance, schema: {type: string}}
        - {in: query, name: path, schema: {type: string}}
        - {in: query, name: offset, schema: {type: integer}}
        - {in: query, name: limit, schema: {type: integer}}
      responses:
        200: {description: Plan per video, counts by action}
    """
    from services import audio_cleanup
    from services import embedded_sweep as sweep

    scope, error = _scope_from(request.args)
    if scope is None:
        return jsonify({"error": error}), 400
    try:
        offset = max(0, int(request.args.get("offset", 0)))
        limit = min(
            PREVIEW_MAX_VIDEOS, max(1, int(request.args.get("limit", PREVIEW_DEFAULT_VIDEOS)))
        )
    except ValueError:
        return jsonify({"error": "offset and limit must be integers"}), 400

    items = sweep.list_videos(scope)
    page = items[offset : offset + limit]
    counts = {audio_cleanup.ACTION_KEEP: 0, audio_cleanup.ACTION_REMOVE: 0}
    videos = []
    for item in page:
        plan = audio_cleanup.plan_video(item)
        for track in plan.tracks:
            counts[track.action] += 1
        videos.append(plan.as_dict())
    end = offset + len(page)
    return jsonify(
        {
            "scope": scope,
            "total_videos": len(items),
            "offset": offset,
            "limit": limit,
            "next_offset": end if end < len(items) else None,
            "counts": counts,
            "videos": videos,
            **_settings(),
        }
    ), 200


@bp.route("/run", methods=["POST"])
def run():
    """Start the cleanup in the background. ``dry_run`` defaults to true.

    ``limit`` caps this run; ``resume`` continues behind the last run of the same scope
    and keep list. A real run needs ``audio_cleanup_allow_remove``.

    A real run (``dry_run`` false) needs ``"acknowledge_risk": true`` in the body, else 409
    ``risk_ack_required`` with the warning, the setting and ``examples_url``. Dry runs never ask.
    ---
    post:
      summary: Run the audio-track cleanup
      responses:
        202: {description: Started}
        400: {description: Bad scope}
        409: {description: "Already running, switched off in the settings, or risk_ack_required"}
    """
    from services import audio_cleanup as job
    from services import embedded_sweep as sweep
    from services import risk_gate

    body = request.get_json(silent=True) or {}
    scope, error = _scope_from(body)
    if scope is None:
        return jsonify({"error": error}), 400
    dry_run = _flag(body.get("dry_run"), True)
    if not dry_run and not risk_gate.acknowledged(body):
        return jsonify(risk_gate.risk_payload("audio_cleanup_allow_remove")), 409
    try:
        limit = max(1, int(body.get("limit") or RUN_DEFAULT_LIMIT))
    except (TypeError, ValueError):
        return jsonify({"error": "limit must be an integer"}), 400
    try:
        started = job.start(
            current_app._get_current_object(),
            sweep.list_videos(scope),
            scope=scope,
            dry_run=dry_run,
            limit=limit,
            resume=_flag(body.get("resume")),
        )
    except job.AudioCleanupRefusedError as exc:
        return jsonify(
            {"error": "this action is switched off in the settings", "code": exc.code}
        ), 409
    if not started:
        return jsonify({"error": "a cleanup is already running", "code": "busy"}), 409
    state = job.get_state()
    return jsonify(
        {
            "status": "started",
            "dry_run": dry_run,
            "total": state["total"],
            "remaining": state["remaining"],
        }
    ), 202


@bp.route("/status", methods=["GET"])
def status():
    """Progress of the running or last cleanup."""
    from services import audio_cleanup as job

    return jsonify({**job.get_state(), **_settings()}), 200


@bp.route("/cancel", methods=["POST"])
def cancel():
    """Stop a running cleanup after the video it is working on."""
    from services import audio_cleanup as job

    return jsonify({"cancelling": job.cancel()}), 200
