"""Stream sweep API — every embedded text track as a sidecar, unwanted languages out of the container.

GET  /api/v1/repair/stream-sweep         — preview: the plan for a page of videos (changes nothing)
POST /api/v1/repair/stream-sweep/run     — run it in the background (dry run unless told otherwise)
GET  /api/v1/repair/stream-sweep/status  — progress of the running or last run
POST /api/v1/repair/stream-sweep/cancel  — stop after the current video
"""

import logging

from flask import Blueprint, current_app, jsonify, request

from routes._instance import SERIES, request_instance, validated_instance

logger = logging.getLogger(__name__)

bp = Blueprint("repair_stream_sweep", __name__, url_prefix="/api/v1/repair/stream-sweep")

#: Videos probed and planned per preview request (a library holds thousands).
PREVIEW_MAX_VIDEOS = 50
PREVIEW_DEFAULT_VIDEOS = 25
RUN_DEFAULT_LIMIT = 500


def _scope_from(source) -> tuple[dict | None, str | None]:
    """``(scope, error)`` from query args or a JSON body."""
    kind = (source.get("scope") or "all").lower()
    if kind == "all":
        return {"type": "all"}, None
    if kind == "series":
        try:
            series_id = int(source.get("series_id"))
        except (TypeError, ValueError):
            return None, "series_id is required for scope=series"
        named = validated_instance(SERIES, source.get("instance"))
        return {
            "type": "series",
            "series_id": series_id,
            "instance": named or request_instance(SERIES),
        }, None
    if kind == "video":
        path = source.get("path")
        if not path:
            return None, "path is required for scope=video"
        return {"type": "video", "path": str(path)}, None
    return None, f"unknown scope {kind!r}"


def _flag(value, default=False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.lower() in ("1", "true", "yes")
    return bool(value)


def _allowed() -> dict:
    from config import get_settings
    from services.foreign_track_cleanup import cleanup_keep_languages

    settings = get_settings()
    return {
        "allow_extract": bool(getattr(settings, "embedded_sweep_allow_extract", False)),
        "allow_remove": bool(getattr(settings, "embedded_sweep_allow_remove", False)),
        # The languages the default profile keeps; a title's own profile can add more.
        "keep_languages": sorted(cleanup_keep_languages({}) or ()),
    }


@bp.route("", methods=["GET"])
def preview():
    """Plan for one page of videos. Probes only that page; writes nothing.
    ---
    get:
      summary: Preview the embedded track sweep
      parameters:
        - {in: query, name: scope, schema: {type: string, enum: [all, series, video]}}
        - {in: query, name: series_id, schema: {type: integer}}
        - {in: query, name: instance, schema: {type: string}}
        - {in: query, name: path, schema: {type: string}}
        - {in: query, name: offset, schema: {type: integer}}
        - {in: query, name: limit, schema: {type: integer}}
      responses:
        200:
          description: Plan per video, counts by action
    """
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
    counts = dict.fromkeys(sweep.ACTIONS, 0)
    videos = []
    for item in page:
        plan = sweep.plan_video(item)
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
            **_allowed(),
        }
    ), 200


@bp.route("/run", methods=["POST"])
def run():
    """Start a sweep in the background. ``dry_run`` defaults to true.

    ``limit`` caps this run; ``resume`` continues behind the last run of the same scope
    and actions. ``remaining`` is how many videos are left for the next resume.
    A real run that removes tracks (``remove`` true, ``dry_run`` false) needs
    ``"acknowledge_risk": true`` in the body, else 409 ``risk_ack_required`` with the warning,
    the setting and ``examples_url``. Dry runs and extract-only runs never ask.
    ---
    post:
      summary: Run the embedded track sweep
      responses:
        202: {description: Started}
        400: {description: Bad scope}
        409: {description: "Already running, switched off in the settings, or risk_ack_required"}
    """
    from services import embedded_sweep as sweep
    from services import embedded_sweep_job as job
    from services import risk_gate

    body = request.get_json(silent=True) or {}
    scope, error = _scope_from(body)
    if scope is None:
        return jsonify({"error": error}), 400
    extract = _flag(body.get("extract"))
    remove = _flag(body.get("remove"))
    dry_run = _flag(body.get("dry_run"), True)
    if not extract and not remove:
        return jsonify({"error": "choose extract, remove or both"}), 400
    if remove and not dry_run and not risk_gate.acknowledged(body):
        return jsonify(risk_gate.risk_payload("embedded_sweep_allow_remove")), 409
    try:
        limit = max(1, int(body.get("limit") or RUN_DEFAULT_LIMIT))
    except (TypeError, ValueError):
        return jsonify({"error": "limit must be an integer"}), 400

    try:
        started = job.start(
            current_app._get_current_object(),
            sweep.list_videos(scope),
            scope=scope,
            extract=extract,
            remove=remove,
            dry_run=dry_run,
            limit=limit,
            resume=_flag(body.get("resume")),
        )
    except sweep.SweepRefusedError as exc:
        return jsonify(
            {"error": "this action is switched off in the settings", "code": exc.code}
        ), 409
    if not started:
        return jsonify({"error": "a sweep is already running", "code": "busy"}), 409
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
    """Progress of the running or last sweep."""
    from services import embedded_sweep_job as job

    return jsonify({**job.get_state(), **_allowed()}), 200


@bp.route("/cancel", methods=["POST"])
def cancel():
    """Stop a running sweep after the video it is working on."""
    from services import embedded_sweep_job as job

    return jsonify({"cancelling": job.cancel()}), 200
