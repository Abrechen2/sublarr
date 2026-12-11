"""Legacy entry point of the action log — a thin wrapper around record_action.

New writers call ``services.action_log.record_action`` (docs/ACTION_LOG.md).
"""

import logging

logger = logging.getLogger(__name__)


def log_activity(
    event_type: str,
    *,
    file_path: str | None = None,
    status: str = "success",
    details: dict | None = None,
) -> None:
    """Log an old-style activity event. Safe to call anywhere — never raises."""
    from services.action_log import action_from_legacy, record_action

    language = details.get("language") if isinstance(details, dict) else None
    record_action(
        action_from_legacy(event_type, status, details),
        event_type=event_type,
        file_path=file_path,
        status=status,
        details=details,
        language=language,
    )


def get_activity(
    page: int = 1,
    per_page: int = 50,
    event_type: str | None = None,
) -> dict:
    """Return paginated activity log entries (see services.action_log_query)."""
    from db.repositories.activity import ActivityFilter
    from services.action_log_query import list_actions

    return list_actions(ActivityFilter(event_type=event_type), page=page, per_page=per_page)
