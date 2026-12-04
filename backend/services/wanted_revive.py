"""Give exhausted wanted items a bounded second chance.

Attempt exhaustion is permanent and provider-blind: an item that burned its
attempts while a provider was broken, misconfigured or down stays parked
forever, and fixing that provider afterwards does nothing for it (#199, #197).

Two triggers, one mechanism:

* **Time** — items exhausted for longer than
  ``wanted_revive_exhausted_after_days`` come back on a schedule. Off by
  default; reviving on its own is a behaviour change nobody asked for on
  upgrade.
* **A provider became usable again** — enabling one, storing credentials for
  one, or one recovering makes the earlier verdict stale for every item that
  gave up while it was unavailable.

Both funnel through ``reset_search_attempts``, which already owns the full set
of fields that gate eligibility. Selecting here and resetting there keeps one
definition of "put this back in rotation".
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

logger = logging.getLogger(__name__)


def _targeting_enabled(settings) -> bool:
    return bool(getattr(settings, "wanted_revive_targeted", True))


def _lang_base(code: str | None) -> str:
    return (code or "").strip().lower().replace("_", "-").split("-")[0]


def _provider_serves(provider, item: dict, settings) -> bool:
    """Could ``provider`` deliver anything for this item?

    Judged on the item's target language only, as the issue asks. A provider
    that is not instantiated, or declares no languages, is not ruled out.
    Providers expose no media-type capability, so that half of #37's smaller
    step is not decidable here.
    """
    langs = {_lang_base(c) for c in (getattr(provider, "languages", None) or ())}
    target = _lang_base(item.get("target_language") or getattr(settings, "target_language", ""))
    return not langs or not target or target in langs


def _group_by_servable(ids: list[int], provider_names: list[str], settings) -> dict[tuple, list]:
    """Group item ids by the trigger providers that can serve them; unservable
    items are left out (they stay parked)."""
    from db.repositories.wanted import WantedRepository
    from providers import get_provider_manager

    manager = get_provider_manager()
    repo = WantedRepository()
    providers = {n: manager.get_provider(n) for n in provider_names}
    groups: dict[tuple, list[int]] = {}
    for item_id in ids:
        item = repo.get_wanted_item(item_id)
        if not item:
            continue
        usable = tuple(
            n
            for n in provider_names
            if providers[n] is None or _provider_serves(providers[n], item, settings)
        )
        if usable:
            groups.setdefault(usable, []).append(item_id)
    return groups


def _revive(
    *, idle_since, limit: int, reason: str, trigger_providers: list[str] | None = None
) -> int:
    from config import peek_settings
    from db.repositories.wanted import WantedRepository

    settings = peek_settings()
    repo = WantedRepository()
    targeted = bool(trigger_providers) and _targeting_enabled(settings)
    ids = repo.find_exhausted_ids(
        max_attempts=getattr(settings, "wanted_max_search_attempts", 3),
        adaptive=getattr(settings, "wanted_adaptive_backoff_enabled", True),
        idle_since=idle_since,
        # Unservable items drop out below, so the cap applies after that.
        limit=None if targeted else limit,
    )
    if not ids:
        return 0
    if targeted:
        groups = _group_by_servable(ids, list(trigger_providers), settings)
        revived = 0
        budget = limit
        for names, group in groups.items():
            if budget <= 0:
                break
            chosen = group[:budget]
            revived += repo.reset_search_attempts(chosen, revive_providers=list(names))
            budget -= len(chosen)
        logger.info(
            "wanted revive (%s): %d of %d exhausted item(s) put back in rotation, targeted",
            reason,
            revived,
            len(ids),
        )
        return revived
    revived = repo.reset_search_attempts(ids)
    logger.info("wanted revive (%s): %d item(s) put back in rotation", reason, revived)
    return revived


def targeted_providers(item: dict, profile_allowed: list[str] | None) -> list[str] | None:
    """The providers a revived item's next search is limited to, or ``None``.

    ``None`` means normal rotation: no target recorded, the switch is off, the
    record is unreadable, or none of the recorded providers is usable any more
    (disabled again, or outside the item's profile). Falling back beats a
    search that asks nobody.
    """
    from config import peek_settings

    raw = item.get("revive_providers")
    if not raw or not _targeting_enabled(peek_settings()):
        return None
    try:
        names = [n for n in json.loads(raw) if isinstance(n, str)]
    except (TypeError, ValueError):
        logger.warning("wanted revive: unreadable revive_providers %r ignored", raw)
        return None
    from providers import get_provider_manager

    manager = get_provider_manager()
    allowed = set(profile_allowed or [])
    usable = [
        n for n in names if manager.get_provider(n) is not None and (not allowed or n in allowed)
    ]
    return usable or None


def finish_targeted_pass(item_id: int, used: list[str] | None = None) -> None:
    """End the one targeted pass: clear the target, and after a genuine miss put
    the item back to exhausted so it does not fall through to normal rotation.

    A pass nobody answered (provider error, stop) keeps the target — it has
    not happened yet. Found rows are normally deleted already. ``used`` are the
    providers the pass asked: one added to the item meanwhile is still pending.
    """
    from config import peek_settings
    from db.repositories.wanted import WantedRepository

    repo = WantedRepository()
    item = repo.get_wanted_item(item_id)
    if not item or not item.get("revive_providers"):
        return
    if item.get("status") == "found":
        repo.end_targeted_pass(item_id)
    elif item.get("failure_kind") in ("no_result", "no_result_slow"):
        cap = getattr(peek_settings(), "wanted_max_search_attempts", 3)
        repo.end_targeted_pass(
            item_id, park_at_count=max(cap, item.get("search_count") or 0), used=used
        )


def revive_exhausted_by_age() -> int:
    """Scheduler tick — module level and free of closures so it can be pickled
    into the APScheduler job store."""
    from config import peek_settings

    settings = peek_settings()
    days = getattr(settings, "wanted_revive_exhausted_after_days", 0) or 0
    if days <= 0:
        logger.debug("wanted revive: disabled (wanted_revive_exhausted_after_days=0)")
        return 0
    return _revive(
        idle_since=datetime.now(UTC) - timedelta(days=days),
        limit=getattr(settings, "wanted_revive_max_per_run", 200),
        reason=f"idle for more than {days} days",
    )


def revive_after_provider_change(provider_names: list[str] | None = None) -> int:
    """A provider became usable again, so the earlier "no result" verdicts are
    stale (#197).

    No age restriction: the whole point is that fixing a provider should have
    retroactive effect. The per-run cap still applies, so a large parked
    backlog returns in slices rather than flooding the next cycle.
    """
    from config import peek_settings

    settings = peek_settings()
    names = ", ".join(provider_names or []) or "provider configuration changed"
    revived = _revive(
        idle_since=None,
        limit=getattr(settings, "wanted_revive_max_per_run", 200),
        reason=names,
        trigger_providers=list(provider_names or []),
    )
    if provider_names and _targeting_enabled(settings):
        _merge_into_pending(list(provider_names), settings)
    return revived


def _merge_into_pending(provider_names: list[str], settings) -> int:
    """Add the new trigger to items that still wait for their targeted pass.

    A second provider enabled before the first one's search ran used to be lost: the
    item was no longer exhausted, so the revive skipped it, and its pass asked only the
    first provider. The new provider joins the target when it can serve the item.
    """
    from db.repositories.wanted import WantedRepository
    from providers import get_provider_manager

    repo = WantedRepository()
    manager = get_provider_manager()
    providers = {n: manager.get_provider(n) for n in provider_names}
    merged = 0
    for item in repo.find_pending_revive():
        try:
            current = [n for n in json.loads(item["revive_providers"]) if isinstance(n, str)]
        except (TypeError, ValueError):
            continue
        add = [
            n
            for n in provider_names
            if n not in current
            and (providers[n] is None or _provider_serves(providers[n], item, settings))
        ]
        if add:
            repo.set_revive_providers(item["id"], [*current, *add])
            merged += 1
    if merged:
        logger.info("wanted revive: %d pending item(s) got the new provider(s) added", merged)
    return merged
