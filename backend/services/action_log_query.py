"""Read side of the action log: the response shape of GET /activity and its facets."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

from db.repositories.activity import ActivityFilter, ActivityLogRepository
from services.action_log import ACTION_GROUPS, group_of, title_from_path

logger = logging.getLogger(__name__)

_EPISODE_IN_PATH = re.compile(r"\b(S\d{1,3}E\d{1,4})\b", re.IGNORECASE)


def _json(raw: str | None, row_id: int, column: str):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("action log: row %d has unreadable %s", row_id, column)
        return None


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite hands back naive datetimes
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def _undo(row, now: datetime) -> dict | None:
    if not row.undo_kind:
        return None
    expires = row.undo_expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    expired = expires is not None and expires <= now
    return {
        "kind": row.undo_kind,
        "ref": row.undo_ref,
        "expires_at": _iso(expires),
        "undone_at": _iso(row.undone_at),
        "expired": expired,
        "available": row.undone_at is None and not expired,
    }


def _episode_label(params: dict | None, file_path: str | None) -> str | None:
    if isinstance(params, dict) and params.get("season_episode"):
        return str(params["season_episode"])
    match = _EPISODE_IN_PATH.search(file_path or "")
    return match.group(1).upper() if match else None


def serialize(row, now: datetime | None = None) -> dict:
    """One action-log row in the stable API shape (docs/ACTION_LOG.md)."""
    now = now or datetime.now(UTC)
    params = _json(row.params_json, row.id, "params_json")
    return {
        "id": row.id,
        "event_type": row.event_type,
        "action": row.action or "other",
        "group": group_of(row.action),
        "status": row.status,
        "trigger": row.triggered_by,
        "job_id": row.job_id,
        "job_run_id": row.job_run_id,
        "file_path": row.file_path,
        "subject_title": row.subject_title or title_from_path(row.file_path),
        "episode_label": _episode_label(params, row.file_path),
        "series_id": row.series_id,
        "movie_id": row.movie_id,
        "episode_id": row.episode_id,
        "standalone_series_id": row.standalone_series_id,
        "standalone_movie_id": row.standalone_movie_id,
        "instance_name": row.instance_name,
        "language": row.language,
        "summary_key": row.summary_key or row.action or "other",
        "params": params,
        "details": _json(row.details_json, row.id, "details_json"),
        "undo": _undo(row, now),
        "created_at": _iso(row.created_at),
    }


def list_actions(f: ActivityFilter, page: int, per_page: int) -> dict:
    rows, total = ActivityLogRepository().find(f, page, per_page)
    now = datetime.now(UTC)
    return {
        "data": [serialize(r, now) for r in rows],
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": max(1, -(-total // per_page)),
    }


def action_facets() -> dict:
    raw = ActivityLogRepository().facets()
    groups: dict[str, int] = {}
    actions = []
    for action, count in raw["actions"]:
        name = action or "other"
        groups[group_of(action)] = groups.get(group_of(action), 0) + count
        actions.append({"action": name, "group": group_of(action), "count": count})
    return {
        "all_groups": list(ACTION_GROUPS),
        "groups": [{"group": g, "count": c} for g, c in groups.items()],
        "actions": actions,
        "triggers": [{"trigger": t, "count": c} for t, c in raw["triggers"]],
        "series": [
            {"series_id": sid, "instance_name": inst, "title": title, "count": count}
            for sid, inst, title, count in raw["series"]
        ],
    }
