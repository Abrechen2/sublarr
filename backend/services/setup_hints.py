"""Setup hints: required setup that is missing or broken, and features worth switching on.

Behind the badge on the Settings entry and the list on top of Settings > General.
Required hints cannot be hidden; recommended ones can, and the choice is persisted.
Nothing here switches anything on: a hint only names the page where it is configured,
and for settings that change files the risk confirmation there stays the only way in.

The request never waits for another service. Reachability of Sonarr, Radarr and the
translation backend is checked in the background and cached; until the first answer
the response says ``checking``. No routes imports.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from services.risk_gate import DESTRUCTIVE_SETTINGS

logger = logging.getLogger(__name__)

DISMISSED_KEY = "setup_hints_dismissed"
REQUIRED = "required"
RECOMMENDED = "recommended"
PROBE_TTL_S = 300
PROVIDER_TTL_S = 60

_CONNECTIONS = "/settings/connections"
_AUTOMATION = "/settings/automation/subtitle"


@dataclass(frozen=True)
class Recommendation:
    """A feature that counts as set up once every one of ``settings`` is on."""

    settings: tuple[str, ...]
    path: str
    field: str | None = None


RECOMMENDATIONS: dict[str, Recommendation] = {
    "stream_sweep": Recommendation(
        ("embedded_sweep_allow_extract", "embedded_sweep_allow_remove"), _AUTOMATION
    ),
    "audio_cleanup": Recommendation(("audio_cleanup_allow_remove",), _AUTOMATION),
    "translation": Recommendation(("translation_enabled",), "/settings/translation"),
    "auto_sync": Recommendation(
        ("auto_sync_after_download",),
        "/settings/automation/post-processing",
        "auto_sync_after_download",
    ),
}


@dataclass(frozen=True)
class Target:
    """One service to reach; ``fingerprint`` changes when its configuration does."""

    name: str
    fingerprint: str
    run: Callable[[], bool]
    label: str = ""


_lock = threading.Lock()
_probes: dict[str, tuple[bool, float]] = {}
_in_flight: set[str] = set()
_providers: tuple[str, float, bool] | None = None


def reset_cache() -> None:
    global _providers
    with _lock:
        _probes.clear()
        _in_flight.clear()
        _providers = None


# --- seams ---------------------------------------------------------------------------


def _provider_status() -> list[dict]:
    from providers import get_provider_manager

    return get_provider_manager().get_provider_status()


def _submit(fn: Callable[[], None]) -> None:
    from flask import current_app

    from services.background_tasks import submit_background

    app = current_app._get_current_object()  # type: ignore[attr-defined]

    def run() -> None:
        with app.app_context():
            fn()

    submit_background(run)


def _probe_target(target: Target) -> bool:
    return target.run()


# --- reachability --------------------------------------------------------------------


def _check(targets: list[Target]) -> None:
    for target in targets:
        try:
            ok = bool(_probe_target(target))
        except Exception:
            logger.debug("Setup hint probe for %s failed", target.name, exc_info=True)
            ok = False
        with _lock:
            _probes[target.fingerprint] = (ok, time.monotonic())
            _in_flight.discard(target.fingerprint)


def _reachability(targets: list[Target]) -> tuple[list[Target], bool]:
    """The targets last seen unreachable, and whether one has no answer yet."""
    now = time.monotonic()
    with _lock:
        due = [
            t
            for t in targets
            if t.fingerprint not in _in_flight
            and (t.fingerprint not in _probes or now - _probes[t.fingerprint][1] > PROBE_TTL_S)
        ]
        _in_flight.update(t.fingerprint for t in due)
    if due:
        _submit(lambda: _check(due))
    with _lock:
        down = [t for t in targets if t.fingerprint in _probes and not _probes[t.fingerprint][0]]
        checking = any(t.fingerprint not in _probes for t in targets)
    return down, checking


def _arr_probe(client_class, url: str, api_key: str) -> Callable[[], bool]:
    return lambda: client_class(url, api_key).health_check()[0]


# --- required ------------------------------------------------------------------------


def _hint(hint_id: str, path: str, severity: str = REQUIRED, **extra) -> dict:
    return {
        "id": hint_id,
        "severity": severity,
        "path": path,
        "field": None,
        "risk_keys": [],
        "warnings": [],
        "params": {},
        "dismissed": False,
        **extra,
    }


def _half_configured(url: str, api_key: str, instances_json: str) -> bool:
    try:
        instances = json.loads(instances_json) if instances_json else []
    except (json.JSONDecodeError, TypeError):
        instances = []
    if isinstance(instances, list) and instances:
        return any(not (i.get("url") and i.get("api_key")) for i in instances)
    return bool(url) != bool(api_key)


def _arr_hints(settings) -> tuple[list[dict], list[Target]]:
    """Hints for half-filled Sonarr/Radarr settings, and the probe targets of the usable ones."""
    from config import get_radarr_instances, get_sonarr_instances
    from radarr_client import RadarrClient
    from sonarr_client import SonarrClient

    hints: list[dict] = []
    targets: list[Target] = []
    for name, instances, client_class in (
        ("sonarr", get_sonarr_instances(), SonarrClient),
        ("radarr", get_radarr_instances(), RadarrClient),
    ):
        if _half_configured(
            getattr(settings, f"{name}_url"),
            getattr(settings, f"{name}_api_key"),
            getattr(settings, f"{name}_instances_json"),
        ):
            hints.append(_hint(f"{name}_incomplete", _CONNECTIONS))
        targets += [
            Target(
                name,
                f"{name}|{inst['url']}|{inst['api_key']}",
                _arr_probe(client_class, inst["url"], inst["api_key"]),
                inst.get("name") or "",
            )
            for inst in instances
        ]
    return hints, targets


def _has_standalone_source(settings) -> bool:
    if not settings.standalone_enabled:
        return False
    from db.standalone import get_watched_folders

    return bool(get_watched_folders())


def _has_usable_provider(settings) -> bool:
    global _providers
    key = f"{settings.providers_enabled}|{settings.providers_hidden}"
    now = time.monotonic()
    cached = _providers
    if cached and cached[0] == key and now - cached[1] < PROVIDER_TTL_S:
        return cached[2]
    try:
        usable = any(
            p.get("enabled")
            and p.get("initialized")
            and p.get("circuit_breaker_state") != "open"
            and not (p.get("stats") or {}).get("auto_disabled")
            for p in _provider_status()
        )
    except Exception:
        logger.warning("Setup hints could not read the provider list", exc_info=True)
        return True  # unknown is not a verified failure
    _providers = (key, now, usable)
    return usable


def _translation(profile: dict) -> tuple[dict | None, Target | None]:
    """The "incomplete" hint of the configured backend, or its probe target."""
    from db.config import get_config_entry
    from translation import get_translation_manager

    name = (
        profile.get("translation_backend")
        or get_config_entry("translation_default_backend")
        or "ollama"
    )
    manager = get_translation_manager()
    backend = manager.get_backend(name)
    label = getattr(backend, "display_name", name)
    config = manager.backend_config(name) if backend else {}
    if backend is None or any(
        field.get("required") and not (config.get(field["key"]) or field.get("default"))
        for field in backend.config_fields
    ):
        return (
            _hint("translation_incomplete", "/settings/translation", params={"name": label}),
            None,
        )
    fingerprint = f"translation|{name}|{sorted(config.items())}"
    return None, Target("translation", fingerprint, lambda: backend.health_check()[0], label)


# --- assembly ------------------------------------------------------------------------


def dismissed_ids() -> set[str]:
    from db.config import get_config_entry

    try:
        stored = json.loads(get_config_entry(DISMISSED_KEY) or "[]")
    except (json.JSONDecodeError, TypeError):
        return set()
    return {i for i in stored if i in RECOMMENDATIONS} if isinstance(stored, list) else set()


def set_dismissed(hint_id: str, dismissed: bool) -> None:
    from db.config import save_config_entry

    ids = dismissed_ids()
    ids = ids | {hint_id} if dismissed else ids - {hint_id}
    save_config_entry(DISMISSED_KEY, json.dumps(sorted(ids)))


def _recommended(settings) -> list[dict]:
    hidden = dismissed_ids()
    hints = []
    for hint_id, rec in RECOMMENDATIONS.items():
        if all(getattr(settings, key, False) for key in rec.settings):
            continue
        risky = [key for key in rec.settings if key in DESTRUCTIVE_SETTINGS]
        hints.append(
            _hint(
                hint_id,
                rec.path,
                RECOMMENDED,
                field=rec.field,
                risk_keys=risky,
                warnings=[DESTRUCTIVE_SETTINGS[key].changes for key in risky],
                dismissed=hint_id in hidden,
            )
        )
    return hints


def collect() -> dict:
    """``{hints, count, checking}``; ``count`` is what the badge shows."""
    from config import get_settings
    from db.profiles import get_default_profile

    settings = get_settings()
    profile = get_default_profile()
    hints, targets = _arr_hints(settings)

    if not targets and not hints and not _has_standalone_source(settings):
        hints.append(_hint("media_source", _CONNECTIONS))
    if not any(str(lang).strip() for lang in profile.get("target_languages") or []):
        hints.append(_hint("target_language", "/settings/subtitles/languages"))
    if not _has_usable_provider(settings):
        hints.append(_hint("provider", "/settings/providers"))
    if settings.translation_enabled:
        hint, target = _translation(profile)
        if hint:
            hints.append(hint)
        if target:
            targets.append(target)

    down, checking = _reachability(targets)
    for target in down:
        hint_id = f"{target.name}_unreachable"
        if any(h["id"] == hint_id for h in hints):
            continue
        path = "/settings/translation" if target.name == "translation" else _CONNECTIONS
        hints.append(_hint(hint_id, path, params={"name": target.label}))

    hints += _recommended(settings)
    return {
        "hints": hints,
        "count": sum(1 for h in hints if not h["dismissed"]),
        "checking": checking,
    }
