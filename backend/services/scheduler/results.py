"""What a scheduled run reports: the counts a job returned ("12 found").

A job function may return an int (one count) or a dict of counts; the tick
wrapper stores the numeric part in ``scheduler_job_runs.result_json`` so the
statistics can show per-job results. Everything else is dropped: a result is
a summary for people, never a place for paths, errors or nested detail.
"""

from __future__ import annotations

import json
import logging
import math

logger = logging.getLogger(__name__)

#: Most keys kept from one result; a job that reports more is cut, not refused.
MAX_RESULT_KEYS = 16
#: Longest key kept; longer keys are dropped.
MAX_KEY_LENGTH = 40

# Keys that describe a state or a duration rather than something the run did.
# They are kept for "last result" but never summed across runs.
NON_ADDITIVE_KEYS: frozenset[str] = frozenset(
    {"duration_seconds", "duration", "disk_pct", "total_wanted", "total"}
)


def _is_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return not (isinstance(value, float) and not math.isfinite(value))


def summarize_job_result(value: object) -> dict[str, int | float] | None:
    """The numeric summary of a job's return value, or None when it has none."""
    if _is_number(value):
        return {"count": value}  # type: ignore[dict-item]
    if not isinstance(value, dict):
        return None
    out: dict[str, int | float] = {}
    for key, item in value.items():
        if len(out) >= MAX_RESULT_KEYS:
            break
        if isinstance(key, str) and len(key) <= MAX_KEY_LENGTH and _is_number(item):
            out[key] = item
    return out or None


def encode_job_result(value: object) -> str | None:
    """``summarize_job_result`` as the JSON stored in the run row."""
    summary = summarize_job_result(value)
    if summary is None:
        return None
    try:
        return json.dumps(summary, sort_keys=True)
    except (TypeError, ValueError):
        logger.warning("scheduler: could not encode a job result %r", summary, exc_info=True)
        return None


def decode_job_result(raw: str | None) -> dict[str, int | float] | None:
    """The stored result; None for an empty or unreadable value (never raises)."""
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("scheduler: unreadable result_json %r", raw[:80])
        return None
    return summarize_job_result(parsed)
