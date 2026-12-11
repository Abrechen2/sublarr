"""activity_log (action log) retention cleanup.

Registered as the ``activity_log_cleanup`` JobSpec. Reads
``settings.activity_log_retention_days`` at tick time so a settings change
takes effect on the next fire without a restart; 0 keeps the log forever.
"""

import logging
from datetime import UTC, datetime, timedelta

from config import get_settings
from db.repositories.activity import ActivityLogRepository

logger = logging.getLogger(__name__)

_BATCH_SIZE = 5000
_DEFAULT_RETENTION_DAYS = 365


def delete_old_activity(retention_days: int | None = None, batch_size: int = _BATCH_SIZE) -> int:
    """Delete action-log rows older than ``retention_days``; return how many."""
    if retention_days is None:
        retention_days = int(
            getattr(get_settings(), "activity_log_retention_days", _DEFAULT_RETENTION_DAYS) or 0
        )
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    deleted = ActivityLogRepository().delete_older_than(cutoff, batch_size)
    logger.info("activity_log_cleanup: deleted %d rows older than %s", deleted, cutoff)
    return deleted
