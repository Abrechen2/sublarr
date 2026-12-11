"""Action log routes — GET /api/v1/activity, /activity/facets and the undo of an entry."""

import logging
from datetime import UTC, datetime

from flask import Blueprint, current_app, jsonify, request

from db.repositories.activity import ActivityFilter
from services.action_log import ACTION_GROUPS, ACTIONS, TRIGGERS
from services.action_log_query import action_facets, list_actions
from utils.pagination import MAX_PAGE

bp = Blueprint("activity", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)

_MAX_PER_PAGE = 200
_MAX_TEXT = 200
# Legacy ?type= values (event_type), plus the event types of the newer groups.
VALID_EVENT_TYPES = frozenset(
    {
        "download",
        "extract",
        "delete",
        "scan",
        "search",
        "translate",
        "cleanup",
        "sync",
        "repair",
        "other",
    }
)


class _BadFilterError(ValueError):
    pass


def _int_arg(name: str) -> int | None:
    raw = request.args.get(name)
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except ValueError:
        raise _BadFilterError(name) from None


def _date_arg(name: str) -> datetime | None:
    raw = request.args.get(name)
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise _BadFilterError(name) from None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _filter_from_args() -> ActivityFilter:
    event_type = request.args.get("type") or None
    if event_type and event_type not in VALID_EVENT_TYPES:
        raise _BadFilterError("type")

    groups = [g for g in (request.args.get("group") or "").split(",") if g]
    if any(g not in ACTION_GROUPS for g in groups):
        raise _BadFilterError("group")
    actions = [a for a in (request.args.get("action") or "").split(",") if a]
    if any(a not in ACTIONS for a in actions):
        raise _BadFilterError("action")
    selected = tuple(actions) + tuple(a for g in groups for a in ACTION_GROUPS[g])

    triggers = tuple(t for t in (request.args.get("trigger") or "").split(",") if t)
    if any(t not in TRIGGERS for t in triggers):
        raise _BadFilterError("trigger")
    text = (request.args.get("q") or "").strip()[:_MAX_TEXT] or None

    return ActivityFilter(
        event_type=event_type,
        actions=selected,
        include_unknown_besides=ACTIONS if "other" in groups else None,
        series_id=_int_arg("series_id"),
        movie_id=_int_arg("movie_id"),
        standalone_series_id=_int_arg("standalone_series_id"),
        instance_name=request.args.get("instance_name"),
        triggers=triggers,
        status=request.args.get("status") or None,
        since=_date_arg("since"),
        until=_date_arg("until"),
        text=text,
    )


@bp.route("/activity", methods=["GET"])
def list_activity():
    """Return the action log, newest first, filtered and paginated.

    Query: page, per_page, type (legacy event_type), group (comma list),
    action (comma list), series_id, movie_id, standalone_series_id,
    instance_name, trigger (comma list), status, since, until (ISO 8601), q (title/path text).
    """
    try:
        page = min(max(1, int(request.args.get("page", 1))), MAX_PAGE)
        per_page = min(_MAX_PER_PAGE, max(1, int(request.args.get("per_page", 50))))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid pagination parameters"}), 400
    try:
        flt = _filter_from_args()
    except _BadFilterError as exc:
        return jsonify({"error": f"Invalid filter: {exc.args[0]}"}), 400
    return jsonify(list_actions(flt, page=page, per_page=per_page)), 200


@bp.route("/activity/facets", methods=["GET"])
def activity_facets():
    """Filter options for the history view: counts per group, action, trigger, series."""
    return jsonify(action_facets()), 200


def _refused(refused) -> tuple:
    return jsonify({"error": refused.message, "code": refused.code}), refused.http_status


@bp.route("/activity/<int:action_id>/undo", methods=["POST"])
def undo_activity(action_id: int):
    """Revert one action-log entry (docs/ACTION_LOG.md, undo contract).

    200 ``{status: "undone", entry, undone_entry_id}``; 202 ``{status:
    "running", handle, entry}`` for a video restore that runs in the
    background (poll ``/activity/undo/jobs/<handle>``). A refusal answers
    4xx/500 with ``{error, code}`` and changes nothing.
    """
    from services.action_undo import undo
    from services.action_undo_kinds import UndoRefusedError

    try:
        status, body = undo(action_id, current_app._get_current_object())
    except UndoRefusedError as refused:
        return _refused(refused)
    return jsonify(body), status


@bp.route("/activity/<int:action_id>/undo", methods=["GET"])
def undo_activity_preflight(action_id: int):
    """Whether the entry can be undone now: ``{available, code?, message?,
    background?, estimate_minutes?}``. Changes nothing."""
    from services.action_undo import preflight

    return jsonify(preflight(action_id)), 200


@bp.route("/activity/undo/jobs/<handle>", methods=["GET"])
def undo_job(handle: str):
    """State of a background undo: ``{status: running|done|failed, code?, message?, entry?}``."""
    from services.action_undo import job_state

    state = job_state(handle) if handle.isalnum() else None
    if state is None:
        return jsonify({"error": "Undo run not found", "code": "not_found"}), 404
    return jsonify(state), 200
