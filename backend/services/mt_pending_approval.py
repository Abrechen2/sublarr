"""Approve pending originals — one item or a batch in the background.

A pending original is a genuine subtitle the re-seek job found for an episode
that only has a machine translation (see ``services.mt_reseek``). Approving it
runs a real provider search and install, about 30 seconds per item, so a batch
cannot be a single request: ``claim_batch`` + ``run_batch`` process the items
one after another on a background thread and publish progress through
``batch_state`` for the pending list to report.

Every approval — single or batched — goes through ``approve_one``, so a batch
gets exactly the single-item guarantees: an original that does not install
leaves the machine translation in place and keeps the pending marker.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, datetime

from services.background_tasks import submit_background

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_state: dict = {"running": False, "total": 0, "done": 0, "installed": 0, "kept": 0, "deferred": 0}


def load_pending_payload(item: dict) -> dict | None:
    """Parse ``item['mt_pending_original']``; ``None`` if absent or unparseable.

    A corrupt marker is logged and treated as "nothing pending" rather than
    raising, so it cannot make the item permanently un-actionable.
    """
    raw = item.get("mt_pending_original")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("mt-pending: unparseable mt_pending_original for wanted %s", item.get("id"))
        return None


def approve_one(item: dict, payload: dict) -> str:
    """Install the pending original; clear the marker only when it installed.

    Returns ``"installed"``, ``"deferred"`` (the provider that found the original
    was temporarily unavailable, so the miss says nothing) or ``"kept"``.
    """
    import provider_reach
    from db.wanted import set_mt_pending_original
    from services.mt_reseek import _replace_original

    with provider_reach.watch_unavailable() as unavailable:
        installed = _replace_original(item, payload)
    if not installed:
        provider = payload.get("provider")
        reasons = dict.fromkeys(reason for name, reason in unavailable if name == provider)
        if not reasons:
            return "kept"
        logger.info(
            "mt-pending: wanted %s deferred, %s temporarily unavailable (%s)",
            item.get("id"),
            provider,
            ", ".join(reasons),
        )
        return "deferred"
    # On success the wanted row is deleted by the normal success path; this
    # is then a harmless no-op.
    set_mt_pending_original(item["id"], None)
    return "installed"


def batch_state() -> dict:
    """A copy of the current (or last) batch's progress."""
    with _lock:
        return dict(_state)


def claim_batch(item_ids: list[int]) -> bool:
    """Mark a batch as running; False if one is already in progress."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, total=len(item_ids), done=0, installed=0, kept=0, deferred=0)
        return True


def start_batch(app, item_ids: list[int]) -> bool:
    """Claim and submit a batch; False if one is already running."""
    if not claim_batch(item_ids):
        return False
    try:
        submit_background(run_batch, app, list(item_ids))
    except Exception:
        # Only the worker clears the claim; without one it would stay "running".
        with _lock:
            _state["running"] = False
        raise
    return True


# A provider that rate-limited a burst is parked for a few minutes; the batch waits
# that out (it runs in the background) instead of skipping every item behind it.
_MAX_PAUSE_WAIT_S = 15 * 60
_PAUSE_POLL_S = 20


def _pause_remaining_seconds(name: str) -> float:
    """Seconds until the auto-disable of ``name`` ends (0 when it is usable)."""
    from db.providers import get_disabled_providers, is_provider_auto_disabled

    if not is_provider_auto_disabled(name):
        return 0.0
    for entry in get_disabled_providers():
        if entry.get("provider_name") == name and entry.get("disabled_until"):
            until = datetime.fromisoformat(str(entry["disabled_until"]))
            if until.tzinfo is None:
                until = until.replace(tzinfo=UTC)
            return max(0.0, (until - datetime.now(UTC)).total_seconds())
    return float("inf")


def _provider_paused(payload: dict) -> bool:
    """True when the provider that found the original stays unusable for too long.

    Installing re-runs the search, so it cannot reproduce a hit from a provider
    that is cooling down after a rate limit. A short pause is waited out; a long
    one defers the item (its marker stays) rather than churning its sidecars and
    reporting a misleading miss.
    """
    name = payload.get("provider")
    if not name:
        return False
    waited = 0.0
    while True:
        remaining = _pause_remaining_seconds(name)
        if remaining <= 0:
            return False
        if waited + remaining > _MAX_PAUSE_WAIT_S:
            return True
        step = min(remaining + 1, _PAUSE_POLL_S)
        time.sleep(step)
        waited += step


def run_batch(app, item_ids: list[int]) -> None:
    """Approve each item in order; a failing item never stops the batch."""
    from db.wanted import get_wanted_item

    try:
        for item_id in item_ids:
            outcome = "kept"
            try:
                with app.app_context():
                    item = get_wanted_item(item_id)
                    payload = load_pending_payload(item) if item else None
                    if item and payload is not None:
                        if _provider_paused(payload):
                            logger.info(
                                "mt-pending batch: wanted %s deferred, %s is paused",
                                item_id,
                                payload.get("provider"),
                            )
                            outcome = "deferred"
                        else:
                            outcome = approve_one(item, payload)
            except Exception:
                logger.exception("mt-pending batch: approving wanted %s failed", item_id)
            with _lock:
                _state["done"] += 1
                _state[outcome] += 1
    finally:
        with _lock:
            _state["running"] = False
        logger.info("mt-pending batch finished: %s", batch_state())


def reset_for_tests() -> None:
    with _lock:
        _state.update(running=False, total=0, done=0, installed=0, kept=0, deferred=0)
