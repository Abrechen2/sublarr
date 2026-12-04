"""Opt-in anonymous usage statistics: consent state, install id, payload, ping job.

See docs/superpowers/specs/2026-07-09-anonymous-usage-stats-design.md.
Telemetry is best-effort and opt-in — it must never affect the running app.
"""

import json
import logging
import platform
import re
import uuid
from datetime import UTC, datetime

import requests

logger = logging.getLogger(__name__)

CONSENT_KEY = "usage_stats_consent"
INSTALL_ID_KEY = "usage_stats_install_id"
_VALID_CONSENT = {"unset", "granted", "denied"}

LAST_SENT_KEY = "usage_stats_last_sent"

# One list, two users: ``build_usage_payload`` drops any group that contains one
# of these keys, and the regression test asserts the finished payload is clean.
# Categories: file paths, titles, URLs, API keys/secrets, IPs, hostnames.
FORBIDDEN_PAYLOAD_FIELDS = frozenset(
    {
        "path",
        "paths",
        "file_path",
        "filepath",
        "folder",
        "root_folder",
        "title",
        "titles",
        "series_title",
        "movie_title",
        "filename",
        "url",
        "urls",
        "base_url",
        "api_key",
        "apikey",
        "token",
        "secret",
        "password",
        "ip",
        "ip_address",
        "host",
        "hostname",
        "domain",
        "mac",
        "username",
        "email",
    }
)
_URL_VALUE = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_IPV4_VALUE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(:\d+)?$")

_last_sent_cache: dict | None = None

_ARCH_MAP = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


# --- consent + install id --------------------------------------------------


def get_consent() -> str:
    """Return the consent state: ``unset`` | ``granted`` | ``denied``."""
    from db.config import get_config_entry

    value = get_config_entry(CONSENT_KEY)
    return value if value in _VALID_CONSENT else "unset"


def set_consent(value: str) -> None:
    """Persist the consent state. Raises ``ValueError`` on an invalid value."""
    if value not in _VALID_CONSENT:
        raise ValueError(f"invalid consent value: {value!r}")
    from db.config import save_config_entry

    save_config_entry(CONSENT_KEY, value)
    if value == "denied":
        clear_last_sent()


def find_forbidden_fields(payload, _prefix: str = "") -> list[str]:
    """Return dotted locations of forbidden keys or URL/IP-looking values."""
    found: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            where = f"{_prefix}{key}"
            if str(key).lower() in FORBIDDEN_PAYLOAD_FIELDS:
                found.append(where)
            else:
                found.extend(find_forbidden_fields(value, f"{where}."))
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            found.extend(find_forbidden_fields(value, f"{_prefix}{i}."))
    elif isinstance(payload, str) and (_URL_VALUE.search(payload) or _IPV4_VALUE.match(payload)):
        found.append(_prefix.rstrip("."))
    return found


def record_last_sent(payload: dict) -> None:
    """Remember the exact payload that was transmitted (memory + config DB).

    Stores nothing beyond the payload itself and the send time.
    """
    global _last_sent_cache
    from db.config import save_config_entry

    record = {"payload": payload, "sent_at": datetime.now(UTC).isoformat()}
    _last_sent_cache = record
    try:
        save_config_entry(LAST_SENT_KEY, json.dumps(record))
    except Exception as e:
        logger.debug("usage-stats: could not persist the last payload: %s", e)


def get_last_sent() -> dict | None:
    """Return ``{"payload", "sent_at"}`` of the last transmission, or None."""
    from db.config import get_config_entry

    try:
        raw = get_config_entry(LAST_SENT_KEY)
        if raw:
            record = json.loads(raw)
            if isinstance(record, dict) and isinstance(record.get("payload"), dict):
                return record
        return None
    except Exception as e:
        logger.debug("usage-stats: could not read the last payload: %s", e)
        return _last_sent_cache


def clear_last_sent() -> None:
    """Forget the stored payload (consent withdrawn)."""
    global _last_sent_cache
    _last_sent_cache = None
    from db.config import save_config_entry

    save_config_entry(LAST_SENT_KEY, "")


def get_or_create_install_id() -> str:
    """Return the anonymous install id, generating+persisting it on first call.

    A purely random uuid4 — never derived from IP, hostname, MAC, or paths.
    """
    from db.config import get_config_entry, save_config_entry

    existing = get_config_entry(INSTALL_ID_KEY)
    if existing:
        return existing
    new_id = uuid.uuid4().hex
    save_config_entry(INSTALL_ID_KEY, new_id)
    return new_id


def get_stats_endpoint() -> str:
    """Return the configured ping endpoint (empty string = disabled)."""
    from config import get_settings

    return getattr(get_settings(), "stats_endpoint", "")


# --- payload ---------------------------------------------------------------


def bucket_library_size(n: int) -> str:
    """Map an item count to a coarse deployment-size bucket (never an exact count)."""
    if n < 100:
        return "<100"
    if n < 1000:
        return "100-1k"
    if n < 10000:
        return "1k-10k"
    return "10k+"


def detect_arch() -> str:
    """Return the normalised CPU arch: ``amd64`` | ``arm64`` (raw value otherwise)."""
    machine = platform.machine().lower()
    return _ARCH_MAP.get(machine, machine)


def detect_db_backend() -> str:
    """Return ``postgres`` if the DB URL targets Postgres, else ``sqlite``."""
    from config import get_settings

    url = getattr(get_settings(), "database_url", "") or ""
    return "postgres" if url.startswith("postgres") else "sqlite"


def _enabled_providers() -> list[str]:
    """Effective enabled provider names for the anonymous provider-popularity stat.

    ``providers_enabled`` is a comma-separated allow-list, but an EMPTY value
    means "all registered providers enabled" (see ProviderManager) — which is the
    default for most installs. Returning ``[]`` there made every default install
    under-report as "no providers", so the public chart only ever reflected the
    handful of users who manually curated a subset. Resolve empty to the full
    registered set so the common case is represented faithfully.
    """
    from config import get_settings

    raw = getattr(get_settings(), "providers_enabled", "") or ""
    if raw.strip():
        return [p.strip() for p in raw.split(",") if p.strip()]
    try:
        from providers.registry import _PROVIDER_CLASSES

        return sorted(_PROVIDER_CLASSES.keys())
    except Exception:
        # Telemetry is best-effort — never break a ping over provider resolution.
        return []


_DELIVERING_WINDOW_DAYS = 30
_PROVIDER_NAME_CAP = 40
_PROVIDER_LIST_CAP = 50


def _curated_providers() -> tuple[bool, list[str]]:
    """``(curated, explicit_list)`` — did the operator pick a provider subset?

    Deliberately the opposite of ``_enabled_providers()``: an empty allow-list
    means "all registered", and that function resolves it to the full registry
    so the core field describes what is actually in play. Useful, but it makes
    every default install indistinguishable from one that hand-picked all 29 —
    which is why the public popularity chart read 27-30 for nearly every
    provider. Here an empty list is reported as what it is: no choice made.
    """
    from config import get_settings

    raw = getattr(get_settings(), "providers_enabled", "") or ""
    names = [p.strip()[:_PROVIDER_NAME_CAP] for p in raw.split(",") if p.strip()]
    return (bool(names), names[:_PROVIDER_LIST_CAP])


def _delivering_providers() -> list[str]:
    """Provider names that produced at least one subtitle in the last 30 days.

    Names only, no counts — the payload rule is enum/bool/bucket throughout,
    and a per-provider tally would also be a rough fingerprint of library size.
    Machine-translation rows carry a ``provider_name`` too (the translation
    backend); they are not a provider result and are excluded.
    """
    from datetime import timedelta

    from sqlalchemy import select

    from db.models.providers import SubtitleDownload
    from extensions import db

    cutoff = datetime.now(UTC) - timedelta(days=_DELIVERING_WINDOW_DAYS)
    try:
        rows = db.session.execute(
            select(SubtitleDownload.provider_name)
            .where(
                SubtitleDownload.downloaded_at >= cutoff,
                SubtitleDownload.source == "provider",
            )
            .distinct()
        ).all()
    except Exception as e:
        _safe_rollback()
        logger.debug("usage-stats: delivering-providers query failed: %s", e)
        return []
    names = sorted({(r[0] or "").strip()[:_PROVIDER_NAME_CAP] for r in rows} - {""})
    return names[:_PROVIDER_LIST_CAP]


def _providers_group() -> dict:
    """Curation and delivery, kept apart — see ``_curated_providers`` for why.

    ``enabled`` is what the operator chose, ``delivering`` is what actually
    earned its keep. The two answer different questions and the core
    ``providers_enabled`` field answers neither.
    """
    curated, enabled = _curated_providers()
    return {
        "curated": curated,
        "enabled": enabled,
        "delivering": _delivering_providers(),
    }


# --- anonymous extension groups (features / env / scale) -------------------
#
# Every field below is an enum, bool, or bucket — never a raw count, URL,
# model name, or key. Each reader is defensive (getattr / try-except) so a
# missing or malformed source silently degrades to a safe default rather than
# breaking a ping. See docs/superpowers/specs/2026-07-16-telemetry-extension-
# gdpr-design.md §4-5a.

_KNOWN_MEDIA_SERVER_TYPES = frozenset({"jellyfin", "emby", "plex", "kodi"})


def _safe_rollback() -> None:
    """Roll back a failed telemetry query so it can't poison the session."""
    try:
        from extensions import db

        db.session.rollback()
    except Exception:
        logger.debug(
            "Could not roll back the DB session after a failed telemetry query", exc_info=True
        )


def _translation_backend_type(settings) -> str:
    """Coarse translation backend TYPE — ``ollama`` | ``openai`` | ``none``.

    Reports only the *family* (local Ollama vs. an external API backend), never
    the concrete backend name, model, or URL. ``none`` means translation is
    disabled. Any non-Ollama backend (openai-compat, gemini, deepl, …) maps to
    the external ``openai`` bucket — the payload contract is the three-value
    enum from the design spec, so external engines share one type.
    """
    try:
        if not getattr(settings, "translation_enabled", False):
            return "none"
        backend = (getattr(settings, "translation_default_backend", "") or "").strip().lower()
        if backend == "ollama":
            return "ollama"
        return "openai" if backend else "none"
    except Exception:
        return "none"


def _media_server_type(settings) -> str:
    """Primary media-server TYPE — jellyfin | emby | plex | kodi | multiple | none.

    Reads only the ``type`` of each configured instance from
    ``media_servers_json`` (plus the legacy single Jellyfin/Emby field); never a
    URL, name, or key. When several *distinct* types are configured, reports
    ``multiple`` (rather than picking one arbitrarily) so the enum stays honest.
    """
    try:
        types: list[str] = []
        raw = (getattr(settings, "media_servers_json", "") or "").strip()
        if raw:
            import json

            for entry in json.loads(raw):
                if not isinstance(entry, dict):
                    continue
                t = str(entry.get("type", "")).strip().lower()
                if t in _KNOWN_MEDIA_SERVER_TYPES:
                    types.append(t)
        # Legacy single Jellyfin/Emby integration (jellyfin_url/jellyfin_api_key).
        if not types and (getattr(settings, "jellyfin_url", "") or "").strip():
            types.append("jellyfin")
        distinct = list(dict.fromkeys(types))
        if not distinct:
            return "none"
        if len(distinct) == 1:
            return distinct[0]
        return "multiple"
    except Exception:
        return "none"


def _arr_connected(settings, url_field: str, key_field: str, json_field: str) -> bool:
    """True if a Sonarr/Radarr integration is configured (single or multi-instance).

    Only tests presence — never sends the URL or key itself.
    """
    try:
        url = (getattr(settings, url_field, "") or "").strip()
        key = (getattr(settings, key_field, "") or "").strip()
        if url and key:
            return True
        raw = (getattr(settings, json_field, "") or "").strip()
        if raw:
            import json

            arr = json.loads(raw)
            return isinstance(arr, list) and len(arr) > 0
    except Exception:
        logger.debug("Could not parse the stored list for the usage stats", exc_info=True)
    return False


def _auth_type(settings) -> str:
    """Auth mode TYPE — ``none`` | ``ui`` | ``proxy`` (never a credential)."""
    try:
        if getattr(settings, "proxy_auth_enabled", False):
            return "proxy"
        if (getattr(settings, "api_key", "") or "").strip():
            return "ui"
    except Exception:
        logger.debug("Could not determine the auth mode for the usage stats", exc_info=True)
    return "none"


def _update_channel(version: str) -> str:
    """Derive the release channel from the version suffix.

    ``-rc.N`` -> ``rc``, ``-beta`` -> ``beta``, otherwise ``stable``.
    """
    v = (version or "").lower()
    if "-rc" in v:
        return "rc"
    if "-beta" in v:
        return "beta"
    return "stable"


def _count_distinct(*columns) -> int:
    """Sum of distinct non-null counts across the given ORM columns (0 on error)."""
    try:
        from sqlalchemy import func, select

        from extensions import db

        total = 0
        for col in columns:
            total += int(
                db.session.execute(
                    select(func.count(func.distinct(col))).where(col.isnot(None))
                ).scalar()
                or 0
            )
        return total
    except Exception:
        _safe_rollback()
        return 0


def _count_rows(model) -> int:
    """Total row count for an ORM model (0 on error)."""
    try:
        from sqlalchemy import func, select

        from extensions import db

        return int(db.session.execute(select(func.count()).select_from(model)).scalar() or 0)
    except Exception:
        _safe_rollback()
        return 0


def _scale_buckets() -> dict:
    """Coarse deployment-scale buckets — reuses ``bucket_library_size`` on real
    DB counts. Series/movies span both *arr-driven and standalone items."""
    from db.models.core import Job, WantedItem
    from db.models.providers import SubtitleDownload

    series = _count_distinct(WantedItem.sonarr_series_id, WantedItem.standalone_series_id)
    movies = _count_distinct(WantedItem.radarr_movie_id, WantedItem.standalone_movie_id)
    return {
        "series_bucket": bucket_library_size(series),
        "movies_bucket": bucket_library_size(movies),
        "downloads_bucket": bucket_library_size(_count_rows(SubtitleDownload)),
        "translation_jobs_bucket": bucket_library_size(_count_rows(Job)),
    }


def _funnel() -> dict:
    """How far this install actually got — four booleans, no counts.

    The aggregate can say how many installs exist and how many still ping. It
    cannot say anything about *why* the rest stopped, because nothing in the
    payload distinguishes an install that never finished setup from one that
    ran for months and was switched off. On 2026-09-28 that gap was the whole
    story: 108 installs, 56 active, cohort retention down from 33% to 22% in
    six weeks, and no field that could narrow it further than "they left".

    These four are the steps between installing and getting a subtitle, so a
    drop-off lands on one of them. Booleans rather than counts or timestamps:
    the payload contract is enum/bool/bucket, and "has this ever happened"
    answers the question without describing the library.
    """
    from db.models.providers import SubtitleDownload
    from db.models.scheduler import JobRun
    from db.wanted import get_wanted_count

    def _flag(fn) -> bool:
        try:
            return bool(fn())
        except Exception:
            _safe_rollback()
            return False

    def _setup_done() -> bool:
        from db.config import get_config_entry

        return str(get_config_entry("setup_wizard_completed") or "").lower() == "true"

    return {
        # Did they get through the wizard at all?
        "setup_completed": _flag(_setup_done),
        # Did a library ever arrive? Without this, nothing downstream can run.
        "library_scanned": _flag(lambda: get_wanted_count() > 0),
        # Did it ever do work on its own, or was it only ever opened by hand?
        "scheduler_ran": _flag(lambda: _count_rows(JobRun) > 0),
        # The payoff. An install that never reached this got nothing out of it.
        "first_download_done": _flag(lambda: _count_rows(SubtitleDownload) > 0),
    }


def _auto_disabled_count() -> int:
    """Number of providers currently auto-disabled (anonymous fleet-health int)."""
    try:
        from db.providers import get_all_provider_stats_enriched

        stats = get_all_provider_stats_enriched()
        return sum(1 for v in stats.values() if v.get("auto_disabled"))
    except Exception:
        _safe_rollback()
        return 0


def _features(settings) -> dict:
    """Anonymous feature-adoption flags (bool/enum only)."""
    return {
        "translation_enabled": bool(getattr(settings, "translation_enabled", False)),
        "translation_backend": _translation_backend_type(settings),
        "media_server_type": _media_server_type(settings),
        "sonarr_connected": _arr_connected(
            settings, "sonarr_url", "sonarr_api_key", "sonarr_instances_json"
        ),
        "radarr_connected": _arr_connected(
            settings, "radarr_url", "radarr_api_key", "radarr_instances_json"
        ),
        "standalone_mode": bool(getattr(settings, "standalone_enabled", False)),
        "redis_used": bool((getattr(settings, "redis_url", "") or "").strip()),
    }


def _env(settings, version: str) -> dict:
    """Anonymous, low-cardinality environment enums."""
    return {
        "interface_language": str(getattr(settings, "interface_language", "en") or "en"),
        "auth_type": _auth_type(settings),
        "update_channel": _update_channel(version),
    }


def build_usage_payload() -> dict:
    """Build the anonymous usage payload. No IP/hostname/paths/titles/keys.

    The flat core is stable + required; the ``features``/``env``/``scale`` groups
    and ``auto_disabled_count`` are additive extensions. Each extension is
    best-effort — a failure to derive one omits that group rather than breaking
    the ping (older stats-service clients validate the core alone).
    """
    from config import get_settings
    from db.wanted import get_wanted_count
    from version import __version__

    settings = get_settings()
    payload = {
        "install_id": get_or_create_install_id(),
        "version": __version__,
        "arch": detect_arch(),
        "db_backend": detect_db_backend(),
        "providers_enabled": _enabled_providers(),
        "library_size_bucket": bucket_library_size(get_wanted_count()),
        "reported_at": datetime.now(UTC).isoformat(),
    }
    for key, builder in (
        ("features", lambda: _features(settings)),
        ("env", lambda: _env(settings, __version__)),
        ("scale", _scale_buckets),
        ("providers", _providers_group),
        ("funnel", _funnel),
        ("auto_disabled_count", _auto_disabled_count),
    ):
        try:
            group = builder()
            leaked = find_forbidden_fields(group, f"{key}.")
            if leaked:
                logger.warning("usage-stats: dropping %s group, forbidden fields: %s", key, leaked)
                continue
            payload[key] = group
        except Exception as e:
            logger.debug("usage-stats: skipping %s group: %s", key, e)
    return payload


# --- ping + scheduled tick -------------------------------------------------


def send_ping(payload: dict, endpoint: str) -> bool:
    """POST the payload; return success. Never raises (telemetry is best-effort)."""
    try:
        resp = requests.post(endpoint, json=payload, timeout=5)
        return 200 <= resp.status_code < 300
    except Exception as e:
        logger.debug("usage-stats ping failed: %s", e)
        return False


def _forget_url(endpoint: str) -> str:
    """Derive the ``/v1/forget`` URL from the configured ping endpoint base."""
    e = (endpoint or "").strip().rstrip("/")
    if e.endswith("/v1/ping"):
        base = e[: -len("/v1/ping")]
    elif e.endswith("/ping"):
        base = e[: -len("/ping")]
    else:
        base = e
    return f"{base}/v1/forget"


def forget_install(endpoint: str) -> bool:
    """Right-to-erasure (GDPR Art. 17): ``POST {base}/v1/forget {install_id}``.

    Best-effort — returns success, never raises (mirrors ``send_ping``). A no-op
    returning ``False`` when no endpoint is configured.
    """
    if not endpoint:
        return False
    try:
        payload = {"install_id": get_or_create_install_id()}
        resp = requests.post(_forget_url(endpoint), json=payload, timeout=5)
        return 200 <= resp.status_code < 300
    except Exception as e:
        logger.debug("usage-stats forget failed: %s", e)
        return False


def usage_stats_tick() -> None:
    """APScheduler job entrypoint (module-level + picklable).

    No-op unless consent is granted and an endpoint is configured.
    """
    try:
        if get_consent() != "granted":
            return
        endpoint = get_stats_endpoint()
        if not endpoint:
            return
        payload = build_usage_payload()
        if send_ping(payload, endpoint):
            record_last_sent(payload)
    except Exception as e:
        logger.debug("usage_stats_tick error: %s", e)
