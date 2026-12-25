"""Tests for /api/v1/auth/* endpoints."""

import pytest

import ui_auth
from tests.ui_session_helpers import grant_ui_session


@pytest.fixture
def app(monkeypatch):
    from flask import Flask

    from routes.auth_ui import auth_ui_bp

    monkeypatch.setattr(ui_auth, "_get_config_entry", lambda k: None)
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: None)

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test-secret"
    app.register_blueprint(auth_ui_bp)
    return app


def test_status_unconfigured(app, monkeypatch):
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: False)
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: False)
    with app.test_client() as client:
        r = client.get("/api/v1/auth/status")
        assert r.status_code == 200
        data = r.get_json()
        assert data["configured"] is False
        assert data["enabled"] is False
        assert data["authenticated"] is False


def test_setup_set_password(app, monkeypatch):
    saved = {}
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: False)
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: saved.update({k: v}))
    with app.test_client() as client:
        r = client.post(
            "/api/v1/auth/setup", json={"action": "set_password", "password": "hunter2-correct"}
        )
        assert r.status_code == 200
        assert "ui_password_hash" in saved
        assert saved["ui_auth_enabled"] == "true"


def test_setup_disable(app, monkeypatch):
    saved = {}
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: False)
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: saved.update({k: v}))
    with app.test_client() as client:
        r = client.post("/api/v1/auth/setup", json={"action": "disable"})
        assert r.status_code == 200
        assert saved.get("ui_auth_enabled") == "false"


def test_setup_rejected_when_already_configured(app, monkeypatch):
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: True)
    with app.test_client() as client:
        r = client.post("/api/v1/auth/setup", json={"action": "disable"})
        assert r.status_code == 409


def test_setup_rejects_short_password(app, monkeypatch):
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: False)
    with app.test_client() as client:
        r = client.post("/api/v1/auth/setup", json={"action": "set_password", "password": "ab"})
        assert r.status_code == 400


def test_login_correct_password(app, monkeypatch):
    pw_hash = ui_auth.hash_password("correct")
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: True)
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else "true"
    )
    with app.test_client() as client:
        r = client.post("/api/v1/auth/login", json={"password": "correct"})
        assert r.status_code == 200


def test_login_wrong_password(app, monkeypatch):
    pw_hash = ui_auth.hash_password("correct")
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: True)
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else "true"
    )
    with app.test_client() as client:
        r = client.post("/api/v1/auth/login", json={"password": "wrong"})
        assert r.status_code == 401


def test_login_when_auth_disabled_succeeds(app, monkeypatch):
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: False)
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: True)
    with app.test_client() as client:
        r = client.post("/api/v1/auth/login", json={"password": ""})
        assert r.status_code == 200


def test_logout_clears_session(app, monkeypatch):
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.post("/api/v1/auth/logout")
        assert r.status_code == 200
        with client.session_transaction() as sess:
            assert not sess.get("ui_authenticated")


def test_logout_clears_entire_session(app, monkeypatch):
    """Audit 2026-04-30: logout should ``session.clear()`` rather than only
    pop ``ui_authenticated`` so unrelated session keys (CSRF token, last-
    seen markers, future additions) are wiped together — defense in depth.
    """
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
            sess["unrelated_key"] = "stays-around-pre-fix"
        r = client.post("/api/v1/auth/logout")
        assert r.status_code == 200
        with client.session_transaction() as sess:
            assert sess.get("ui_authenticated") is None
            assert sess.get("unrelated_key") is None


def test_change_password_correct(app, monkeypatch):
    pw_hash = ui_auth.hash_password("old")
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else "true"
    )
    saved = {}
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: saved.update({k: v}))
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "old", "new_password": "newpass1-secure"},
        )
        assert r.status_code == 200
        assert "ui_password_hash" in saved


def test_change_password_wrong_current(app, monkeypatch):
    pw_hash = ui_auth.hash_password("old")
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else "true"
    )
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "wrong", "new_password": "newpass1"},
        )
        assert r.status_code == 401


def test_toggle_disable_requires_session(app, monkeypatch):
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: None)
    monkeypatch.setattr(ui_auth, "_has_valid_api_key", lambda: False)
    with app.test_client() as client:
        r = client.post("/api/v1/auth/toggle", json={"enabled": False})
        assert r.status_code == 401


def test_bootstrap_local_access_always_allowed(app, monkeypatch):
    """Local (127.0.0.1) requests get the API key regardless of auth state."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)

    class _FakeSettings:
        api_key = "test-key-123"

    import config

    monkeypatch.setattr(config, "get_settings", lambda: _FakeSettings())
    with app.test_client() as client:
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "127.0.0.1"})
        assert r.status_code == 200
        assert r.get_json()["api_key"] == "test-key-123"


def test_bootstrap_lan_allowed_when_no_auth_at_all(app, monkeypatch):
    """LAN access allowed only when no authentication is configured at all
    (no api_key, no UI auth) — the api_key is just an empty string in that
    case, so there is nothing to leak."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: False)

    class _FakeSettings:
        api_key = ""  # no API auth either

    import config

    monkeypatch.setattr(config, "get_settings", lambda: _FakeSettings())
    with app.test_client() as client:
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "192.168.1.10"})
        assert r.status_code == 200
        assert r.get_json()["api_key"] == ""


def test_bootstrap_lan_blocked_when_api_key_set_no_ui_auth(app, monkeypatch):
    """The audit fix: with api_key set but UI auth disabled, the api_key
    IS a credential gating /api/v1/* — bootstrap must not hand it out to
    non-local unauthenticated callers. Pre-fix this returned 200 + the
    api_key, defeating the entire X-Api-Key gate from any LAN host."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: False)

    class _FakeSettings:
        api_key = "secret-key-must-not-leak"

    import config

    monkeypatch.setattr(config, "get_settings", lambda: _FakeSettings())
    with app.test_client() as client:
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "192.168.1.10"})
        assert r.status_code == 403


def test_bootstrap_local_allowed_when_api_key_set_no_ui_auth(app, monkeypatch):
    """Same config as the audit-fix case but from localhost — still allowed
    (the SPA on the same host needs to bootstrap)."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: False)

    class _FakeSettings:
        api_key = "local-key"

    import config

    monkeypatch.setattr(config, "get_settings", lambda: _FakeSettings())
    with app.test_client() as client:
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "127.0.0.1"})
        assert r.status_code == 200
        assert r.get_json()["api_key"] == "local-key"


def test_bootstrap_lan_blocked_when_auth_enabled_no_session(app, monkeypatch):
    """LAN access is blocked when UI auth is enabled and no session exists."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)
    with app.test_client() as client:
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "192.168.1.10"})
        assert r.status_code == 403


def test_bootstrap_lan_allowed_with_session(app, monkeypatch):
    """LAN access is allowed when UI auth is enabled and session is authenticated."""
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)

    class _FakeSettings:
        api_key = "session-key"

    import config

    monkeypatch.setattr(config, "get_settings", lambda: _FakeSettings())
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.get("/api/v1/auth/bootstrap", environ_base={"REMOTE_ADDR": "192.168.1.10"})
        assert r.status_code == 200
        assert r.get_json()["api_key"] == "session-key"


def test_toggle_disable_with_session(app, monkeypatch):
    saved = {}
    monkeypatch.setattr(ui_auth, "_save_config_entry", lambda k, v: saved.update({k: v}))
    monkeypatch.setattr(ui_auth, "_has_valid_api_key", lambda: False)
    monkeypatch.setattr(ui_auth, "is_ui_auth_enabled", lambda: True)
    pw_hash = ui_auth.hash_password("correct-horse")
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else None
    )
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.post("/api/v1/auth/toggle", json={"enabled": False, "password": "correct-horse"})
        assert r.status_code == 200
        assert saved.get("ui_auth_enabled") == "false"


# GitHub #149: the minimum was 12 and users could not set a normal password.
# The boundary is 8: seven characters are refused, eight are accepted, on
# both the first setup and the password change.
@pytest.mark.parametrize(("password", "status"), [("1234567", 400), ("12345678", 200)])
def test_setup_password_minimum_is_eight(app, monkeypatch, password, status):
    from extensions import limiter

    # /auth/setup allows 5 calls a minute per address, shared with every other
    # test in this worker; the boundary, not the limiter, is under test here.
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(ui_auth, "is_ui_auth_configured", lambda: False)
    with app.test_client() as client:
        r = client.post("/api/v1/auth/setup", json={"action": "set_password", "password": password})
        assert r.status_code == status


@pytest.mark.parametrize(("password", "status"), [("1234567", 400), ("12345678", 200)])
def test_change_password_minimum_is_eight(app, monkeypatch, password, status):
    from extensions import limiter

    monkeypatch.setattr(limiter, "enabled", False)
    pw_hash = ui_auth.hash_password("old")
    monkeypatch.setattr(
        ui_auth, "_get_config_entry", lambda k: pw_hash if k == "ui_password_hash" else "true"
    )
    with app.test_client() as client:
        with client.session_transaction() as sess:
            grant_ui_session(sess)
        r = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "old", "new_password": password},
        )
        assert r.status_code == status
