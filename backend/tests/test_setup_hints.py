"""Setup hints: what the Settings badge counts and the General page lists."""

import pytest

from services import setup_hints

URL = "/api/v1/system/setup-hints"
SONARR = {"sonarr_url": "http://sonarr.test:8989", "sonarr_api_key": "k"}


def _provider(**over):
    return {
        "enabled": True,
        "initialized": True,
        "circuit_breaker_state": "closed",
        "stats": {"auto_disabled": False},
        **over,
    }


@pytest.fixture
def hints_env(temp_db, monkeypatch):
    """App client with a healthy baseline: probes run inline, one usable provider."""
    from app import create_app
    from config import reload_settings

    setup_hints.reset_cache()
    state = {"probe": {}, "providers": [_provider()]}
    monkeypatch.setattr(setup_hints, "_provider_status", lambda: state["providers"])
    monkeypatch.setattr(setup_hints, "_submit", lambda fn: fn())
    monkeypatch.setattr(
        setup_hints, "_probe_target", lambda target: state["probe"].get(target.name, True)
    )
    app = create_app(testing=True)
    app.config["TESTING"] = True

    def configure(**values):
        reload_settings({k: str(v) for k, v in values.items()})
        setup_hints.reset_cache()

    with app.test_client() as client:
        yield client, configure, state
    setup_hints.reset_cache()


def _hints(client):
    data = client.get(URL).get_json()
    return {h["id"]: h for h in data["hints"]}, data["count"]


def test_fresh_install_lists_recommended_features(hints_env):
    client, configure, _ = hints_env
    configure(**SONARR)
    hints, count = _hints(client)
    assert set(hints) == {
        "stream_sweep",
        "audio_cleanup",
        "translation",
        "auto_sync",
        "login",
        "extract",
        "auto_repair",
        "dubtitle",
        "backup",
        "notifications",
    }
    assert all(h["severity"] == "recommended" for h in hints.values())
    assert count == 10


def test_destructive_hints_carry_the_risk_gate_warning(hints_env):
    from services.risk_gate import DESTRUCTIVE_SETTINGS

    client, configure, _ = hints_env
    configure(**SONARR)
    hints, _ = _hints(client)
    for hint_id, key in (
        ("stream_sweep", "embedded_sweep_allow_remove"),
        ("audio_cleanup", "audio_cleanup_allow_remove"),
        ("auto_sync", "auto_sync_after_download"),
    ):
        assert hints[hint_id]["risk_keys"] == [key]
        assert hints[hint_id]["warnings"] == [DESTRUCTIVE_SETTINGS[key].changes]
        assert hints[hint_id]["path"].startswith("/settings/")
    assert hints["translation"]["risk_keys"] == []


def test_enabled_features_drop_out(hints_env):
    client, configure, _ = hints_env
    configure(
        **SONARR,
        embedded_sweep_allow_extract=True,
        embedded_sweep_allow_remove=True,
        audio_cleanup_allow_remove=True,
        auto_sync_after_download=True,
    )
    hints, _ = _hints(client)
    assert set(hints) - {"translation"} == {
        "login",
        "extract",
        "auto_repair",
        "dubtitle",
        "backup",
        "notifications",
    }


def test_no_media_source_is_required(hints_env):
    client, configure, _ = hints_env
    configure()
    hints, _ = _hints(client)
    assert hints["media_source"]["severity"] == "required"


def test_half_configured_arr_is_required(hints_env):
    client, configure, _ = hints_env
    configure(**SONARR, radarr_url="http://radarr.test:7878")
    hints, _ = _hints(client)
    assert hints["radarr_incomplete"]["severity"] == "required"
    assert "media_source" not in hints


def test_unreachable_arr_is_required(hints_env):
    client, configure, state = hints_env
    configure(**SONARR)
    state["probe"] = {"sonarr": False}
    hints, _ = _hints(client)
    assert hints["sonarr_unreachable"]["severity"] == "required"


def test_probe_never_blocks_the_request_and_is_cached(hints_env, monkeypatch):
    client, configure, state = hints_env
    configure(**SONARR)
    pending = []
    monkeypatch.setattr(setup_hints, "_submit", pending.append)
    state["probe"] = {"sonarr": False}
    first = client.get(URL).get_json()
    assert first["checking"] is True
    assert "sonarr_unreachable" not in {h["id"] for h in first["hints"]}
    client.get(URL)
    assert len(pending) == 1
    pending.pop()()
    second = client.get(URL).get_json()
    assert second["checking"] is False
    assert "sonarr_unreachable" in {h["id"] for h in second["hints"]}
    assert pending == []


def test_no_usable_provider_is_required(hints_env):
    client, configure, state = hints_env
    configure(**SONARR)
    state["providers"] = [
        _provider(initialized=False),
        _provider(circuit_breaker_state="open"),
        _provider(stats={"auto_disabled": True}),
        _provider(enabled=False),
    ]
    hints, _ = _hints(client)
    assert hints["provider"]["severity"] == "required"


def test_missing_target_language_is_required(hints_env, monkeypatch):
    client, configure, _ = hints_env
    configure(**SONARR)
    monkeypatch.setattr(
        "db.profiles.get_default_profile",
        lambda: {"target_languages": [], "translation_backend": ""},
    )
    hints, _ = _hints(client)
    assert hints["target_language"]["severity"] == "required"


def test_translation_backend_incomplete(hints_env, monkeypatch):
    from db.config import save_config_entry

    client, configure, _ = hints_env
    configure(**SONARR, translation_enabled=True)
    with client.application.app_context():
        save_config_entry("translation_default_backend", "deepl")
    monkeypatch.setattr(
        "db.profiles.get_default_profile",
        lambda: {"target_languages": ["de"], "translation_backend": ""},
    )
    hints, _ = _hints(client)
    assert hints["translation_incomplete"]["severity"] == "required"
    assert hints["translation_incomplete"]["params"] == {"name": "DeepL"}
    assert "translation" not in hints


def test_translation_backend_unreachable(hints_env, monkeypatch):
    client, configure, state = hints_env
    configure(**SONARR, translation_enabled=True)
    monkeypatch.setattr(
        "db.profiles.get_default_profile",
        lambda: {"target_languages": ["de"], "translation_backend": "ollama"},
    )
    state["probe"] = {"translation": False}
    hints, _ = _hints(client)
    assert hints["translation_unreachable"]["severity"] == "required"


def test_dismiss_and_restore_are_persisted(hints_env):
    from db.config import get_config_entry

    client, configure, _ = hints_env
    configure(**SONARR)
    assert client.post(f"{URL}/audio_cleanup/dismiss").status_code == 200
    with client.application.app_context():
        assert "audio_cleanup" in get_config_entry("setup_hints_dismissed")
    hints, count = _hints(client)
    assert hints["audio_cleanup"]["dismissed"] is True
    assert count == 9
    assert client.delete(f"{URL}/audio_cleanup/dismiss").status_code == 200
    hints, count = _hints(client)
    assert hints["audio_cleanup"]["dismissed"] is False
    assert count == 10


def test_required_and_unknown_hints_cannot_be_dismissed(hints_env):
    client, configure, _ = hints_env
    configure()
    assert client.post(f"{URL}/media_source/dismiss").status_code == 400
    assert client.post(f"{URL}/nope/dismiss").status_code == 404


def _run(job_id, status, minutes_ago):
    from datetime import UTC, datetime, timedelta

    from db.models.scheduler import JobRun
    from extensions import db

    db.session.add(
        JobRun(
            job_id=job_id,
            started_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
            status=status,
        )
    )
    db.session.commit()


def test_a_job_whose_last_run_failed_is_a_problem(hints_env):
    client, configure, _ = hints_env
    configure(**SONARR)
    with client.application.app_context():
        _run("dubtitle_scan", "ok", 60)
        _run("dubtitle_scan", "timeout", 5)
        _run("wanted_search", "error", 60)
        _run("wanted_search", "ok", 5)
    hints, _count = _hints(client)
    assert hints["job_failed_dubtitle_scan"]["severity"] == "problem"
    assert hints["job_failed_dubtitle_scan"]["params"] == {"name": "dubtitle_scan"}
    assert "job_failed_wanted_search" not in hints


def test_a_broken_provider_is_named_while_others_still_work(hints_env):
    client, configure, state = hints_env
    configure(**SONARR)
    state["providers"] = [
        _provider(name="good"),
        _provider(name="nokey", initialized=False),
        _provider(name="failing", stats={"auto_disabled": True}),
        _provider(name="off", enabled=False, initialized=False),
    ]
    hints, _count = _hints(client)
    assert hints["provider_problem"]["params"] == {"name": "nokey, failing"}
    assert "provider" not in hints


def test_unreachable_media_server_is_a_problem(hints_env):
    from db.config import save_config_entry

    client, configure, state = hints_env
    configure(**SONARR)
    with client.application.app_context():
        save_config_entry("media_servers_json", '[{"type": "emby", "url": "http://e.test"}]')
    state["probe"] = {"media_server": False}
    hints, _count = _hints(client)
    assert hints["media_server_unreachable"]["severity"] == "problem"


def test_missing_watched_folder_and_database_trouble(hints_env, monkeypatch, tmp_path):
    client, configure, _ = hints_env
    configure(**SONARR, standalone_enabled=True)
    monkeypatch.setattr(setup_hints, "_watched_folders", lambda: [{"path": str(tmp_path / "gone")}])
    monkeypatch.setattr(setup_hints, "_database_needs_attention", lambda: True)
    hints, _count = _hints(client)
    assert hints["folder_missing"]["params"] == {"name": str(tmp_path / "gone")}
    assert hints["database"]["severity"] == "problem"


def test_problems_cannot_be_dismissed(hints_env, monkeypatch):
    client, configure, _ = hints_env
    configure(**SONARR)
    monkeypatch.setattr(setup_hints, "_database_needs_attention", lambda: True)
    client.post(f"{URL}/database/dismiss")
    hints, _count = _hints(client)
    assert hints["database"]["dismissed"] is False
