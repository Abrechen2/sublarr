"""UI session authentication for Sublarr web interface.

Provides optional single-password protection for the web UI.
API routes accept either a valid UI session OR an X-Api-Key header.
Auth endpoints and /api/v1/health are always exempt.
"""

import hmac
import ipaddress
import json
import logging
import os
import secrets
import sys
import time

import bcrypt
from flask import jsonify, request, session

logger = logging.getLogger(__name__)

# The config keys this module owns. They are set through the auth endpoints,
# which know the rules — changing the password requires the current one, and
# enabling auth requires a password to already exist. Declared here so the
# generic config writer can refuse them instead of offering a second, ruleless
# way to set a password hash.
AUTH_OWNED_CONFIG_KEYS = frozenset(
    {
        "ui_auth_enabled",
        "ui_password_hash",
        "ui_session_secret",
        "ui_session_generation",
        "ui_revoked_sessions",
        # Set on first start and by its own regenerate route, which checks
        # that a person (not just the API key) asks (#71).
        "webhook_secret",
    }
)

_AUTH_FLAG_TTL = 30.0
_auth_enabled_cache: tuple[float, bool] | None = None

# Every session carries the generation it was issued under. Changing the
# password or switching UI auth on or off starts a new generation, which ends
# every older session at once (#73).
_SESSION_GENERATION_KEY = "ui_session_generation"
# Sessions ended by logout, as {sid: expiry epoch}. A Flask session is a signed
# cookie, so without this list a copied cookie outlived its logout (#73).
_REVOKED_SESSIONS_KEY = "ui_revoked_sessions"
_MAX_REVOKED_SESSIONS = 500
# Generation and revocations are read on every API request; same TTL cache as
# the auth flag, dropped on every write in this process.
_session_state_cache: tuple[float, str, dict] | None = None

# A forwarding header means the request came through a reverse proxy, whose
# own private address says nothing about where the client is.
_FORWARDING_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP")
# Tailscale and other overlay VPNs hand out addresses from the shared range.
_SHARED_RANGE = ipaddress.ip_network("100.64.0.0/10")

# One-time token for the first setup from outside the local network (#72).
# Kept in memory and logged at start; the app runs a single worker.
_setup_token: str | None = None


def _get_config_entry(key: str):
    from db.config import get_config_entry

    return get_config_entry(key)


def _save_config_entry(key: str, value: str):
    from db.config import save_config_entry

    save_config_entry(key, value)
    if key == "ui_auth_enabled":
        global _auth_enabled_cache
        _auth_enabled_cache = None
    if key in (_SESSION_GENERATION_KEY, _REVOKED_SESSIONS_KEY):
        global _session_state_cache
        _session_state_cache = None


def _invalidate_cache() -> None:
    global _auth_enabled_cache, _session_state_cache
    _auth_enabled_cache = None
    _session_state_cache = None


# Stored instead of a hash while sign-in is off. The entry has to stay, or the
# instance would count as never set up and offer the first-run screen again.
NO_PASSWORD = "disabled"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    if not password or not hashed or hashed == NO_PASSWORD:
        return False
    return bcrypt.checkpw(password.encode(), hashed.encode())


def is_ui_auth_configured() -> bool:
    return _get_config_entry("ui_password_hash") is not None


def is_ui_auth_enabled() -> bool:
    """Called by check_ui_session on EVERY /api request — cache the flag so
    it costs one ORM query per 30s instead of one per request.

    Reads the module global exactly once into a local variable before
    inspecting it. ``_save_config_entry`` can reassign the global to
    ``None`` from another thread (Flask's default threaded mode) at any
    point; re-reading the global between the ``is not None`` check and the
    subsequent subscript access would risk a ``TypeError`` if that
    reassignment lands in between.
    """
    global _auth_enabled_cache
    cache = _auth_enabled_cache
    now = time.monotonic()
    if cache is not None and (now - cache[0]) < _AUTH_FLAG_TTL:
        return cache[1]
    enabled = _get_config_entry("ui_auth_enabled") == "true"
    _auth_enabled_cache = (now, enabled)
    return enabled


def _get_or_create_secret_key() -> str:
    existing = _get_config_entry("ui_session_secret")
    if existing:
        return existing
    new_secret = secrets.token_hex(32)
    _save_config_entry("ui_session_secret", new_secret)
    return new_secret


def _has_valid_api_key() -> bool:
    from config import get_settings

    # getattr: the origin check calls this on every state-changing request,
    # including under settings objects that carry no api_key field.
    api_key = getattr(get_settings(), "api_key", "")
    if not api_key:
        return False
    provided = request.headers.get("X-Api-Key") or request.args.get("apikey")
    if not provided:
        return False
    return hmac.compare_digest(provided, api_key)


def request_is_local_network() -> bool:
    """Whether the request comes straight from a loopback or private address.

    Signing in without a password and the first setup are limited to these
    (like Sonarr's "disabled for local addresses"). A request through a reverse
    proxy never counts: the proxy may forward the internet.
    """
    if any(request.headers.get(h) for h in _FORWARDING_HEADERS):
        return False
    try:
        addr = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        return False
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_loopback or addr.is_private or addr in _SHARED_RANGE


def _session_state() -> tuple[str, dict]:
    global _session_state_cache
    cache = _session_state_cache
    now = time.monotonic()
    if cache is not None and (now - cache[0]) < _AUTH_FLAG_TTL:
        return cache[1], cache[2]
    generation = _get_config_entry(_SESSION_GENERATION_KEY) or "0"
    try:
        revoked = json.loads(_get_config_entry(_REVOKED_SESSIONS_KEY) or "{}")
    except ValueError:
        logger.warning("Unreadable list of ended UI sessions; starting a new one")
        revoked = {}
    _session_state_cache = (now, generation, revoked)
    return generation, revoked


def _revoked_sessions() -> dict:
    return _session_state()[1]


def _revoke(sid: str, ttl_seconds: float) -> None:
    now = time.time()
    live = {k: v for k, v in _revoked_sessions().items() if v > now}
    live[sid] = now + ttl_seconds
    if len(live) > _MAX_REVOKED_SESSIONS:
        newest = sorted(live.items(), key=lambda kv: kv[1])[-_MAX_REVOKED_SESSIONS:]
        live = dict(newest)
    _save_config_entry(_REVOKED_SESSIONS_KEY, json.dumps(live))


def start_session(*, free: bool = False) -> None:
    """Sign this browser in. ``free`` marks a session issued without a password."""
    session.clear()
    session["ui_authenticated"] = True
    session["ui_generation"] = _session_state()[0]
    session["ui_sid"] = secrets.token_urlsafe(16)
    if free:
        session["ui_free"] = True
    session.permanent = True


def end_session(lifetime_seconds: float) -> None:
    """Sign this browser out and refuse its cookie for the rest of its lifetime."""
    sid = session.get("ui_sid")
    session.clear()
    if sid:
        _revoke(sid, lifetime_seconds)


def end_all_sessions() -> None:
    _save_config_entry(_SESSION_GENERATION_KEY, secrets.token_hex(8))


def has_valid_session() -> bool:
    """Whether the request carries a session that may stand in for the API key.

    A session issued without a password (UI auth disabled) holds only while
    UI auth stays disabled and only for requests from the local network.
    """
    if not session.get("ui_authenticated"):
        return False
    generation, revoked = _session_state()
    if session.get("ui_generation") != generation or session.get("ui_sid") in revoked:
        return False
    if session.get("ui_free"):
        return not is_ui_auth_enabled() and request_is_local_network()
    return True


def request_has_admin_presence() -> bool:
    """A person, not a stored key: a valid UI session or the trusted SSO proxy.

    For actions that run code (plugin install). The API key alone does not
    count: Sonarr, Radarr and Jellyfin may hold it for their webhooks (#71).
    With no API key and UI auth off, the operator chose an open instance.
    """
    if has_valid_session():
        return True
    from proxy_auth import request_has_valid_proxy_auth

    if request_has_valid_proxy_auth():
        return True
    from config import get_settings

    return not get_settings().api_key and not is_ui_auth_enabled()


def setup_token() -> str:
    global _setup_token
    if _setup_token is None:
        _setup_token = secrets.token_urlsafe(18)
    return _setup_token


def setup_allowed(provided_token: str) -> bool:
    """The first setup is open to the local network or the logged token.

    Not to the API key: Sonarr, Radarr and Jellyfin may hold it (#71).
    """
    if request_is_local_network():
        return True
    return bool(provided_token) and hmac.compare_digest(str(provided_token), setup_token())


_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def request_origin_is_foreign() -> bool:
    """Whether a browser sent this request from another origin.

    SameSite=Lax keeps the cookie off cross-site requests, but another app on
    the same host (another port) is the same site, so its pages could make the
    browser send state-changing requests with Sublarr's cookie (#77 N-1).
    No Origin and no Referer means no browser asked cross-site.
    """
    from urllib.parse import urlparse

    source = request.headers.get("Origin") or request.headers.get("Referer")
    if not source:
        return False
    if source == "null":
        return True
    allowed = {request.host.lower()}
    forwarded = request.headers.get("X-Forwarded-Host", "")
    allowed |= {h.strip().lower() for h in forwarded.split(",") if h.strip()}
    return urlparse(source).netloc.lower() not in allowed


_EXEMPT_PATHS = {"/api/v1/health"}
_EXEMPT_PREFIXES = ("/api/v1/auth/", "/socket.io/")


def _setup_blocks_request() -> bool:
    """True for a non-local, unauthenticated request before the first setup (#79)."""
    if request_is_local_network():
        return False
    try:
        configured = is_ui_auth_configured()
    except Exception as exc:  # noqa: BLE001 — fail closed, the setup stays reachable
        logger.warning("Cannot tell whether UI auth is set up (%s); refusing remote API", exc)
        configured = False
    if configured or _has_valid_api_key():
        return False
    from proxy_auth import request_has_valid_proxy_auth

    return not request_has_valid_proxy_auth()


def socket_connect_allowed(provided_key: str) -> bool:
    """The Socket.IO handshake gate — the HTTP API gate's rules (#79).

    /socket.io/ is exempt from check_ui_session, so this has to apply them
    itself: a UI session or the API key (when one is set) opens it; with UI
    auth on, nothing else does; before the first setup only the local
    network does.
    """
    from config import get_settings

    if has_valid_session():
        return True
    api_key = getattr(get_settings(), "api_key", "")
    if api_key:
        return bool(provided_key) and hmac.compare_digest(str(provided_key), api_key)
    from proxy_auth import request_has_valid_proxy_auth

    if request_has_valid_proxy_auth():
        return True
    if is_ui_auth_enabled():
        return False
    return not _setup_blocks_request()


def _refuse_before_setup():
    """403 for a non-local request while the first setup is not done (#79).

    Until then nothing protects the API: logs, config and library were open
    to anyone who reached the port first. The local network keeps working
    (the setup wizard runs there), the setup itself stays open through the
    exempt /api/v1/auth/* with the console token, and API-key clients still
    pass. Once the setup is done (password set, or auth deliberately
    disabled) this never refuses.
    """
    if not _setup_blocks_request():
        return None
    return jsonify(
        {
            "error": "Finish the Sublarr setup first (from the local network or with the "
            "one-time setup token).",
            "setup_required": True,
        }
    ), 403


def init_ui_auth(app):
    try:
        app.config["SECRET_KEY"] = _get_or_create_secret_key()
    except Exception:
        app.config.setdefault("SECRET_KEY", secrets.token_hex(32))

    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # Secure flag: opt-in for HTTPS deployments (incl. TLS-terminating reverse
    # proxies). Defaults to False so plain-HTTP LAN deployments keep working,
    # but operators serving over TLS should set SUBLARR_SESSION_SECURE=1 so the
    # browser never transmits the session cookie over an insecure connection.
    _secure = os.environ.get("SUBLARR_SESSION_SECURE", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    app.config["SESSION_COOKIE_SECURE"] = _secure

    # Enforce session_timeout_minutes from config; default to 8 hours instead of Flask's 31-day default
    from datetime import timedelta

    from config import get_settings

    try:
        settings = get_settings()
        timeout = getattr(settings, "session_timeout_minutes", 0)
        if timeout and timeout > 0:
            app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=timeout)
        else:
            app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
    except Exception:
        # If settings fail to load, use secure default
        app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

    @app.before_request
    def check_same_origin():
        # Every state-changing request that could ride on ambient credentials
        # (the session cookie, or an SSO proxy's cookie) is checked. Exempt
        # are requests with a custom header the app sends — a valid X-Api-Key
        # or X-Requested-With: another site cannot add one without a CORS
        # preflight, and /api sets no CORS headers. That keeps the UI working
        # behind proxies that rewrite the Host header, where the host
        # comparison below would refuse it.
        if request.method not in _UNSAFE_METHODS or not request.path.startswith("/api/"):
            return None
        if request.headers.get("X-Requested-With") or _has_valid_api_key():
            return None
        if request_origin_is_foreign():
            logger.warning(
                "Cross-origin %s %s refused (Origin %r)",
                request.method,
                request.path,
                request.headers.get("Origin") or request.headers.get("Referer"),
            )
            return jsonify({"error": "Cross-origin request refused"}), 403
        return None

    @app.before_request
    def check_ui_session():
        path = request.path
        if path in _EXEMPT_PATHS:
            return None
        for prefix in _EXEMPT_PREFIXES:
            if path.startswith(prefix):
                return None
        if not path.startswith("/api/"):
            return None
        if not is_ui_auth_enabled():
            return _refuse_before_setup()
        if has_valid_session():
            return None
        if _has_valid_api_key():
            return None
        from proxy_auth import request_has_valid_proxy_auth

        if request_has_valid_proxy_auth():
            return None
        # Browser-native <video> streaming authenticates via a path-scoped
        # short-lived token instead of the session cookie / API key (see
        # media_token); honour it here too so playback works under UI auth.
        from media_token import stream_request_has_valid_token

        if stream_request_has_valid_token():
            return None
        return jsonify({"error": "Authentication required"}), 401

    logger.info("UI authentication hook registered")
    try:
        unconfigured = not is_ui_auth_configured()
    except Exception:
        unconfigured = False
    if unconfigured:
        logger.warning(
            "UI auth is not set up yet. From outside the local network, the first "
            "setup asks for a one-time setup token; it is printed to the container "
            "console (docker logs), not to this log."
        )
        # Console only: the log file and the Socket.IO stream are readable through
        # /api/v1/logs, which is open until UI auth is set up, and the redaction
        # layer would mask the value there anyway.
        print(f"Sublarr one-time setup code: {setup_token()}", file=sys.stderr, flush=True)
