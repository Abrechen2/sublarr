"""System health routes — /health, /update.

The /health/detailed route lives in routes/system/health_detailed.py (B1H split).
"""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError
from contextlib import nullcontext as _nullcontext

from flask import current_app, jsonify, request

from extensions import limiter
from routes.system import bp
from version import __version__

logger = logging.getLogger(__name__)

# The basic /health endpoint backs the container HEALTHCHECK. It must return
# well within the Docker healthcheck timeout regardless of how slow any single
# optional dependency is, so the per-request gather of the service probes is
# bounded by this hard budget (seconds). Kept comfortably below the deployed
# healthcheck timeout (10s) so a straggler can never flap the container to
# `unhealthy` while the app is actually serving.
_HEALTH_LIVENESS_BUDGET_S = 3.0

# ─── Update check (GitHub releases) ──────────────────────────────────────────

_GITHUB_REPO = "Abrechen2/sublarr"
_UPDATE_CACHE_TTL = 6 * 60 * 60  # 6 hours
_update_cache: dict = {"result": None, "checked_at": None}


def _is_newer_version(tag: str, current: str) -> bool:
    """Return True if tag represents a newer stable version than current.

    Strips 'v' prefix and pre-release suffixes (e.g. -beta) before comparing
    (major, minor, patch) integer tuples. No external dependencies.
    """

    def _parse(v: str) -> tuple[int, ...]:
        v = v.lstrip("v").split("-")[0]
        try:
            return tuple(int(x) for x in v.split(".")[:3])
        except ValueError:
            return (0, 0, 0)

    return _parse(tag) > _parse(current)


def _health_check_ollama(app=None):
    """Return (dict of service_status entries, overall_healthy bool).

    Ollama is an optional translation backend — its unavailability never marks
    the system unhealthy (overall=None means 'informational only').
    """
    from ollama_client import check_ollama_health

    # The saved model lives in the database; this runs in a worker thread.
    with app.app_context() if app else _nullcontext():
        _, message = check_ollama_health()
    return {"ollama": message}, None


def _health_check_providers(app=None):
    try:
        from providers import get_provider_manager

        ctx = app.app_context() if app else _nullcontext()
        with ctx:
            manager = get_provider_manager()
            provider_statuses = manager.get_provider_status()
        # Count against ENABLED providers only — `get_provider_status` returns
        # every registered class (including plugins the user hasn't configured
        # and built-ins they've removed), which made the health dashboard read
        # "10/22 active" even when every configured provider was healthy.
        enabled = [p for p in provider_statuses if p.get("enabled")]
        total = len(enabled)
        if total == 0:
            return {"providers": "healthy"}, None
        active_count = sum(1 for p in enabled if p.get("healthy"))
        error_count = total - active_count
        if error_count == 0:
            status = "healthy"
        elif error_count == total:
            status = "error"
        else:
            status = "degraded"
        return {"providers": f"{status} ({active_count}/{total} active)"}, None
    except Exception:
        return {"providers": "error"}, None


def _arr_health(kind: str, label: str, get_client) -> tuple[dict, None]:
    """``OK`` when every configured instance answers, else which ones do not."""
    from routes._instance import configured_instance_names

    names = configured_instance_names(kind)
    several = len(names) > 1
    clients = [(name, get_client(name)) for name in names] if several else [("", get_client())]
    problems = []
    status = "OK"
    for name, client in clients:
        if client is None:
            continue
        healthy, message = client.health_check()
        if not healthy:
            problems.append(f"{name}: {message}" if several else message)
        elif not several:
            status = message
    if not any(client for _name, client in clients):
        return {label: "not configured"}, None
    return {label: f"unhealthy: {'; '.join(problems)}" if problems else status}, None


def _health_check_sonarr():
    try:
        from routes._instance import SERIES
        from sonarr_client import get_sonarr_client

        return _arr_health(SERIES, "sonarr", get_sonarr_client)
    except Exception:
        return {"sonarr": "error"}, None


def _health_check_radarr():
    try:
        from radarr_client import get_radarr_client
        from routes._instance import MOVIE

        return _arr_health(MOVIE, "radarr", get_radarr_client)
    except Exception:
        return {"radarr": "error"}, None


def _health_check_media_servers():
    try:
        from mediaserver import get_media_server_manager

        manager = get_media_server_manager()
        ms_health = manager.health_check_all()
        if ms_health:
            healthy_count = sum(1 for h in ms_health if h["healthy"])
            out = {"media_servers": f"{healthy_count}/{len(ms_health)} healthy"}
            for h in ms_health:
                key = f"media_server:{h['name']}"
                out[key] = h["message"] if h["healthy"] else f"unhealthy: {h['message']}"
            return out, None
        return {"media_servers": "none configured"}, None
    except Exception:
        return {"media_servers": "error"}, None


def _caller_is_authenticated() -> bool:
    """Whether /health may include version and service detail for this caller."""
    # Unauthenticated probes (uptime monitors, scanners) receive only the
    # status code (200/503) and the {"status": ...} field — enough for a
    # liveness check, not enough to fingerprint the deployment or learn
    # internal service URLs (e.g. "Cannot connect to Sonarr at
    # http://192.168.1.10:8989" leaks into service_status when Sonarr
    # is down).
    #
    # The "treat caller as authenticated when no api_key configured" path
    # used to ignore ui_auth_enabled — the same auth-layer-composition
    # bug as /auth/bootstrap (audit 2026-04-30). Now exposes details only
    # when no auth is configured at all (api_key="" AND ui_auth=False),
    # matching the truly-open deployment.
    import hmac as _hmac

    import ui_auth as _ui_auth
    from config import get_settings as _get_settings

    _settings = _get_settings()
    _api_key = getattr(_settings, "api_key", None)
    _provided = request.headers.get("X-Api-Key") or request.args.get("apikey", "")
    _key_ok = bool(_api_key and _hmac.compare_digest(_provided, _api_key))
    _session_ok = _ui_auth.has_valid_session()
    try:
        _ui_auth_on = _ui_auth.is_ui_auth_enabled()
    except Exception:
        _ui_auth_on = False
    _no_auth_configured = not _api_key and not _ui_auth_on
    return _key_ok or _session_ok or _no_auth_configured


@bp.route("/health", methods=["GET"])
@limiter.limit("60/minute")
def health():
    """Health check endpoint (no auth required).
    ---
    get:
      security: []
      tags:
        - System
      summary: Basic health check
      description: Returns overall health status, version, and service connectivity. No authentication required.
      responses:
        200:
          description: System is healthy
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                    enum: [healthy, unhealthy]
                  version:
                    type: string
                  services:
                    type: object
                    additionalProperties:
                      type: string
        503:
          description: System is unhealthy
    """
    service_status = {}
    healthy = True
    results_by_name = {}

    _app = current_app._get_current_object()
    # Bound the gather with a hard budget (see _HEALTH_LIVENESS_BUDGET_S) and,
    # crucially, do NOT use `with ThreadPoolExecutor(...)`: its __exit__ calls
    # shutdown(wait=True), which would re-block on the very straggler we just
    # stopped waiting for. Shut down with wait=False and let it finish (and
    # self-expire on its own socket timeout) in the background.
    executor = ThreadPoolExecutor(max_workers=5)
    future_to_name = {
        executor.submit(_health_check_ollama, _app): "ollama",
        executor.submit(_health_check_providers, _app): "providers",
        executor.submit(_health_check_sonarr): "sonarr",
        executor.submit(_health_check_radarr): "radarr",
        executor.submit(_health_check_media_servers): "media_servers",
    }
    try:
        for fut in as_completed(future_to_name, timeout=_HEALTH_LIVENESS_BUDGET_S):
            name = future_to_name[fut]
            try:
                part, overall = fut.result()
                results_by_name[name] = (part, overall)
            except Exception as exc:
                logger.debug("Health check %s failed: %s", name, exc)
                results_by_name[name] = ({name: "error"}, None)
    except FuturesTimeoutError:
        pass  # Stragglers recorded as informational "timeout" entries below.
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    # A check that missed the budget is informational only (overall=None) — a
    # slow optional dependency must never mark the liveness probe unhealthy.
    for name in future_to_name.values():
        if name not in results_by_name:
            results_by_name[name] = ({name: "timeout"}, None)
            logger.debug(
                "Health check %s exceeded %.1fs liveness budget",
                name,
                _HEALTH_LIVENESS_BUDGET_S,
            )

    for name, (part, overall) in results_by_name.items():
        service_status.update(part)
        if overall is False:  # None = optional, False = required service is down
            healthy = False

    # A failed or incomplete startup migration leaves the app serving on a
    # stale schema; that is a hard fault for the container HEALTHCHECK.
    from db.migration_state import get_problem

    migration_problem = get_problem(_app)
    if migration_problem is not None:
        service_status["database_migrations"] = migration_problem.reason
        healthy = False

    status_code = 200 if healthy else 503

    body: dict = {"status": "healthy" if healthy else "unhealthy"}
    if _caller_is_authenticated():
        body["version"] = __version__
        body["services"] = service_status
        from database_guardrails import get_database_block

        body["database"] = get_database_block()
        if migration_problem is not None:
            body["reason"] = migration_problem.reason

    return jsonify(body), status_code


@bp.route("/update", methods=["GET"])
@limiter.limit("10/minute")
def check_update():
    """Check GitHub for a newer stable release.

    Result is cached for 6 hours. Never raises — returns available=false on
    any error so the UI degrades gracefully.
    ---
    get:
      security: []
      tags:
        - System
      summary: Check for updates
      description: Checks GitHub releases for a newer stable version. Cached for 6 hours.
      responses:
        200:
          description: Update check result
          content:
            application/json:
              schema:
                type: object
                properties:
                  available:
                    type: boolean
                  latest:
                    type: string
                    nullable: true
                  current:
                    type: string
                  url:
                    type: string
                    nullable: true
    """

    def update_response(result):
        # Reuse the public release metadata across page reloads in this browser.
        response = jsonify(result)
        response.cache_control.private = True
        response.cache_control.max_age = 120
        return response

    global _update_cache

    now = time.time()
    cached = _update_cache
    if (
        cached["result"] is not None
        and cached["checked_at"] is not None
        and now - cached["checked_at"] < _UPDATE_CACHE_TTL
    ):
        return update_response(cached["result"])

    fallback = {"available": False, "latest": None, "current": __version__, "url": None}
    try:
        import requests as _req

        resp = _req.get(
            f"https://api.github.com/repos/{_GITHUB_REPO}/releases/latest",
            timeout=5,
            headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        )
        if resp.status_code == 200:
            data = resp.json()
            tag = data.get("tag_name", "")
            url = data.get("html_url", "")
            # Skip pre-releases (the /releases/latest endpoint already excludes them,
            # but guard explicitly in case that changes)
            if tag and not data.get("prerelease", False):
                result: dict = {
                    "available": _is_newer_version(tag, __version__),
                    "latest": tag,
                    "current": __version__,
                    "url": url,
                }
            else:
                result = fallback
        else:
            result = fallback
    except Exception:
        result = fallback

    _update_cache = {"result": result, "checked_at": now}
    return update_response(result)
