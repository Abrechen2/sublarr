"""A UI session must never be a cheaper credential than the API key.

Code check 2026-11-05 (Forgejo #70, #72, #73): with UI auth disabled,
``POST /auth/login {}`` handed any caller a session that opened every API
route and ``/auth/bootstrap``, although an API key was set. Sessions could
also not be ended server-side, and anyone could run the first setup.
"""

import pytest
from flask import Flask, jsonify

import auth
import config
import ui_auth
from extensions import limiter

API_KEY = "k" * 64
LAN = {"REMOTE_ADDR": "192.168.1.10"}
REMOTE = {"REMOTE_ADDR": "8.8.4.4"}


class _Settings:
    api_key = API_KEY
    session_timeout_minutes = 0


@pytest.fixture
def store(monkeypatch):
    entries: dict[str, str] = {}
    monkeypatch.setattr(ui_auth, "_get_config_entry", entries.get)

    def save(key, value):
        entries[key] = value
        ui_auth._invalidate_cache()

    monkeypatch.setattr(ui_auth, "_save_config_entry", save)
    monkeypatch.setattr(config, "get_settings", lambda: _Settings())
    monkeypatch.setattr(auth, "get_settings", lambda: _Settings())
    # The limiter is global: an app built by an earlier test in this process
    # leaves it on, and these tests sign in more often than its limits allow.
    monkeypatch.setattr(limiter, "enabled", False)
    ui_auth._invalidate_cache()
    ui_auth._setup_token = None
    yield entries
    ui_auth._invalidate_cache()


@pytest.fixture
def app(store):
    from auth import init_auth
    from routes.auth_ui import auth_ui_bp

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test-secret"
    init_auth(app)
    app.register_blueprint(auth_ui_bp)

    @app.get("/api/v1/config")
    def protected():
        return jsonify({})

    return app


def _disabled(store):
    store["ui_password_hash"] = "disabled"
    store["ui_auth_enabled"] = "false"


def _enabled(store, password="correct-horse"):
    store["ui_password_hash"] = ui_auth.hash_password(password)
    store["ui_auth_enabled"] = "true"


# -- #70: the free session -------------------------------------------------


def test_free_session_from_outside_the_lan_is_refused(app, store):
    _disabled(store)
    with app.test_client() as c:
        assert c.post("/api/v1/auth/login", json={}, environ_base=REMOTE).status_code == 403
        assert c.get("/api/v1/config", environ_base=REMOTE).status_code == 401
        assert c.get("/api/v1/auth/bootstrap", environ_base=REMOTE).status_code == 403


def test_free_session_through_a_reverse_proxy_is_refused(app, store):
    _disabled(store)
    proxied = {"X-Forwarded-For": "8.8.4.4"}
    with app.test_client() as c:
        r = c.post("/api/v1/auth/login", json={}, headers=proxied, environ_base=LAN)
        assert r.status_code == 403
        assert c.get("/api/v1/config", headers=proxied, environ_base=LAN).status_code == 401


def test_free_session_before_setup_is_refused(app, store):
    with app.test_client() as c:
        assert c.post("/api/v1/auth/login", json={}, environ_base=LAN).status_code == 409
        assert c.get("/api/v1/config", environ_base=LAN).status_code == 401


def test_free_session_works_in_the_lan_when_auth_is_disabled(app, store):
    _disabled(store)
    with app.test_client() as c:
        assert c.post("/api/v1/auth/login", json={}, environ_base=LAN).status_code == 200
        assert c.get("/api/v1/config", environ_base=LAN).status_code == 200
        assert c.get("/api/v1/auth/bootstrap", environ_base=LAN).get_json()["api_key"] == API_KEY


def test_free_session_does_not_travel_out_of_the_lan(app, store):
    _disabled(store)
    with app.test_client() as c:
        c.post("/api/v1/auth/login", json={}, environ_base=LAN)
        assert c.get("/api/v1/config", environ_base=REMOTE).status_code == 401


def test_free_session_ends_when_auth_is_enabled(app, store):
    _disabled(store)
    other = app.test_client()
    with app.test_client() as c:
        other.post("/api/v1/auth/login", json={}, environ_base=LAN)
        c.post("/api/v1/auth/login", json={}, environ_base=LAN)
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": True, "new_password": "new-password-1"},
            environ_base=LAN,
        )
        assert r.status_code == 200
        assert other.get("/api/v1/config", environ_base=LAN).status_code == 401
        # whoever just chose the password stays signed in
        assert c.get("/api/v1/config", environ_base=LAN).status_code == 200


# -- #134: switching sign-in off forgets the password ----------------------


def _signed_in(client, password="correct-horse"):
    r = client.post("/api/v1/auth/login", json={"password": password}, environ_base=LAN)
    assert r.status_code == 200


def test_disabling_deletes_the_password(app, store):
    _enabled(store)
    with app.test_client() as c:
        _signed_in(c)
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": False, "password": "correct-horse"},
            environ_base=LAN,
        )
        assert r.status_code == 200
    assert store["ui_password_hash"] == "disabled"
    assert store["ui_auth_enabled"] == "false"


@pytest.mark.parametrize("body", [{}, {"password": "wrong-password"}, {"password": 12345678}])
def test_disabling_needs_the_current_password(app, store, body):
    """Off and on again would otherwise replace a password nobody knew."""
    _enabled(store)
    with app.test_client() as c:
        _signed_in(c)
        r = c.post("/api/v1/auth/toggle", json={"enabled": False, **body}, environ_base=LAN)
        assert r.status_code == 403
        assert r.get_json()["password_required"] is True
    assert store["ui_auth_enabled"] == "true"


@pytest.mark.parametrize("new_password", [None, "", "1234567", 12345678])
def test_enabling_needs_a_new_password(app, store, new_password):
    """A password from long ago must not come back with the switch."""
    _enabled(store)
    store["ui_auth_enabled"] = "false"
    body = {"enabled": True}
    if new_password is not None:
        body["new_password"] = new_password
    with app.test_client() as c:
        c.post("/api/v1/auth/login", json={}, environ_base=LAN)
        r = c.post("/api/v1/auth/toggle", json=body, environ_base=LAN)
        assert r.status_code == 400
    assert store["ui_auth_enabled"] == "false"


def test_enabling_replaces_a_stale_password(app, store):
    _enabled(store, "old-password")
    store["ui_auth_enabled"] = "false"
    with app.test_client() as c:
        c.post("/api/v1/auth/login", json={}, environ_base=LAN)
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": True, "new_password": "new-password-1"},
            environ_base=LAN,
        )
        assert r.status_code == 200
    with app.test_client() as c:
        old = c.post("/api/v1/auth/login", json={"password": "old-password"}, environ_base=LAN)
        assert old.status_code == 401
        _signed_in(c, "new-password-1")


def test_api_key_alone_cannot_choose_a_password(app, store):
    _disabled(store)
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": True, "new_password": "new-password-1"},
            headers={"X-Api-Key": API_KEY},
            environ_base=LAN,
        )
        assert r.status_code == 403
    assert store["ui_password_hash"] == "disabled"


def test_change_password_without_a_password_is_refused_not_a_crash(app, store):
    _disabled(store)
    with app.test_client() as c:
        c.post("/api/v1/auth/login", json={}, environ_base=LAN)
        r = c.post(
            "/api/v1/auth/change-password",
            json={"current_password": "anything", "new_password": "new-password-1"},
            environ_base=LAN,
        )
        assert r.status_code == 401


def test_a_forged_session_without_generation_is_refused(app, store):
    _enabled(store)
    with app.test_client() as c:
        with c.session_transaction() as s:
            s["ui_authenticated"] = True
        assert c.get("/api/v1/config", environ_base=REMOTE).status_code == 401


# -- #73: ending sessions --------------------------------------------------


def _login(c, password="correct-horse"):
    r = c.post("/api/v1/auth/login", json={"password": password}, environ_base=REMOTE)
    assert r.status_code == 200


def test_password_session_opens_the_api(app, store):
    _enabled(store)
    with app.test_client() as c:
        _login(c)
        assert c.get("/api/v1/config", environ_base=REMOTE).status_code == 200


def test_a_copied_cookie_dies_with_logout(app, store):
    _enabled(store)
    with app.test_client() as c:
        _login(c)
        with c.session_transaction() as s:
            stolen = dict(s)
        c.post("/api/v1/auth/logout", environ_base=REMOTE)
    with app.test_client() as thief:
        with thief.session_transaction() as s:
            s.update(stolen)
        assert thief.get("/api/v1/config", environ_base=REMOTE).status_code == 401


def test_password_change_ends_other_sessions(app, store):
    _enabled(store)
    # Plain clients: two nested ``with`` clients unwind each other's contexts.
    other, c = app.test_client(), app.test_client()
    _login(other)
    _login(c)
    r = c.post(
        "/api/v1/auth/change-password",
        json={"current_password": "correct-horse", "new_password": "battery-staple"},
        environ_base=REMOTE,
    )
    assert r.status_code == 200
    assert other.get("/api/v1/config", environ_base=REMOTE).status_code == 401
    assert c.get("/api/v1/config", environ_base=REMOTE).status_code == 200


def test_revocations_expire_and_stay_bounded(store, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ui_auth.time, "time", lambda: now[0])
    for i in range(ui_auth._MAX_REVOKED_SESSIONS + 50):
        ui_auth._revoke(f"sid-{i}", ttl_seconds=60)
    assert len(ui_auth._revoked_sessions()) == ui_auth._MAX_REVOKED_SESSIONS
    now[0] += 61
    ui_auth._revoke("late", ttl_seconds=60)
    assert set(ui_auth._revoked_sessions()) == {"late"}


# -- #72: first setup ------------------------------------------------------


def test_setup_from_outside_the_lan_needs_the_token(app, store):
    with app.test_client() as c:
        r = c.post("/api/v1/auth/setup", json={"action": "disable"}, environ_base=REMOTE)
        assert r.status_code == 403
        assert r.get_json()["setup_token_required"] is True
        assert "ui_auth_enabled" not in store
        r = c.post(
            "/api/v1/auth/setup",
            json={"action": "disable", "setup_token": ui_auth.setup_token()},
            environ_base=REMOTE,
        )
        assert r.status_code == 200


def test_setup_with_a_wrong_token_is_refused(app, store):
    ui_auth.setup_token()
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/setup",
            json={"action": "disable", "setup_token": "nope"},
            environ_base=REMOTE,
        )
        assert r.status_code == 403


def test_setup_from_the_lan_needs_no_token(app, store):
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/setup",
            json={"action": "set_password", "password": "correct-horse"},
            environ_base=LAN,
        )
        assert r.status_code == 200
        assert c.get("/api/v1/config", environ_base=LAN).status_code == 200


def test_the_api_key_alone_cannot_claim_the_setup(app, store):
    """Sonarr and friends may hold the API key; it must not set the password."""
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/setup",
            json={"action": "disable"},
            headers={"X-Api-Key": API_KEY},
            environ_base=REMOTE,
        )
        assert r.status_code == 403
        assert "ui_auth_enabled" not in store


# -- the API key cannot switch sign-in off --------------------------------


def test_the_api_key_alone_cannot_turn_sign_in_off(app, store):
    _enabled(store)
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": False},
            headers={"X-Api-Key": API_KEY},
            environ_base=LAN,
        )
        assert r.status_code == 403
        assert r.get_json()["password_required"] is True
        assert store["ui_auth_enabled"] == "true"


def test_the_api_key_with_the_password_can_switch_sign_in(app, store):
    _enabled(store)
    with app.test_client() as c:
        r = c.post(
            "/api/v1/auth/toggle",
            json={"enabled": False, "password": "correct-horse"},
            headers={"X-Api-Key": API_KEY},
            environ_base=LAN,
        )
        assert r.status_code == 200
        assert store["ui_auth_enabled"] == "false"


# -- locality --------------------------------------------------------------


@pytest.mark.parametrize(
    ("addr", "headers", "local"),
    [
        ("127.0.0.1", {}, True),
        ("::1", {}, True),
        ("10.0.0.4", {}, True),
        ("172.19.0.1", {}, True),
        ("::ffff:192.168.1.20", {}, True),
        ("100.101.102.103", {}, True),  # Tailscale / CGNAT range
        ("fd00::1", {}, True),
        ("8.8.4.4", {}, False),
        ("2a00:1450::1", {}, False),
        ("", {}, False),
        ("192.168.1.2", {"Forwarded": "for=8.8.4.4"}, False),
        ("192.168.1.2", {"X-Real-IP": "8.8.4.4"}, False),
    ],
)
def test_request_is_local_network(addr, headers, local):
    app = Flask(__name__)
    with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": addr}):
        assert ui_auth.request_is_local_network() is local


def test_toggle_is_rate_limited_like_login():
    """/toggle checks the password when called with the API key (#71)."""
    import routes.auth_ui  # noqa: F401 — registers the decorated routes

    decorated = limiter.limit_manager._decorated_limits
    assert "routes.auth_ui.toggle.toggle" in decorated
    assert "routes.auth_ui.login.login" in decorated


# -- #77 N-1: cross-site requests riding on the cookie --------------------


@pytest.fixture
def csrf_app(store):
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test-secret"
    ui_auth.init_ui_auth(app)
    app.config["SECRET_KEY"] = "test-secret"

    @app.post("/api/v1/thing")
    def thing():
        return jsonify({"ok": True})

    _enabled(store)
    return app


def _cookie_client(app):
    c = app.test_client()
    with c.session_transaction() as s:
        s["ui_authenticated"] = True
        s["ui_generation"] = "0"
        s["ui_sid"] = "sid"
    return c


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Origin": "http://localhost"}, 200),
        ({"Origin": "http://localhost:5766"}, 403),  # another app on the same host
        ({"Origin": "https://evil.example"}, 403),
        ({"Origin": "null"}, 403),
        ({"Referer": "http://evil.example/page"}, 403),
        ({"Referer": "http://localhost/settings"}, 200),
        ({}, 200),  # no browser headers: not a cross-site browser request
        (
            {"Origin": "https://sublarr.example", "X-Forwarded-Host": "sublarr.example"},
            200,
        ),
    ],
)
def test_cookie_requests_from_another_origin_are_refused(csrf_app, headers, status):
    r = _cookie_client(csrf_app).post("/api/v1/thing", headers=headers)
    assert r.status_code == status


def test_requests_with_the_api_key_header_are_not_origin_checked(csrf_app):
    # A custom header cannot be sent cross-site without a CORS preflight.
    r = _cookie_client(csrf_app).post(
        "/api/v1/thing", headers={"Origin": "https://evil.example", "X-Api-Key": API_KEY}
    )
    assert r.status_code == 200


def test_toggle_is_origin_checked_too(csrf_app):
    from routes.auth_ui import auth_ui_bp

    csrf_app.register_blueprint(auth_ui_bp)
    r = _cookie_client(csrf_app).post(
        "/api/v1/auth/toggle", json={"enabled": False}, headers={"Origin": "http://localhost:8080"}
    )
    assert r.status_code == 403


def test_cookieless_cross_origin_requests_are_checked_too(csrf_app):
    """An SSO proxy's cookie is ambient too: no session, still checked."""
    r = csrf_app.test_client().post("/api/v1/thing", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_an_invalid_api_key_header_does_not_exempt(csrf_app):
    r = _cookie_client(csrf_app).post(
        "/api/v1/thing", headers={"Origin": "https://evil.example", "X-Api-Key": "wrong"}
    )
    assert r.status_code == 403


def test_the_apps_own_requests_pass_behind_a_host_rewriting_proxy(csrf_app):
    """nginx's default proxy_pass sends Host: <upstream>; the UI must still work."""
    r = _cookie_client(csrf_app).post(
        "/api/v1/thing",
        headers={"Origin": "https://sublarr.example", "X-Requested-With": "XMLHttpRequest"},
    )
    assert r.status_code == 200
