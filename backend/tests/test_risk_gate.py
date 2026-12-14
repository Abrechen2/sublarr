"""Server-side risk acknowledgement: 409 without the flag, success with it, off never asks.

Also the examples endpoint: read-only, bounded, empty when nothing would change.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest

from services import automation_examples, risk_gate

CONFIG = "/api/v1/config"
KEYS = sorted(risk_gate.DESTRUCTIVE_SETTINGS)
FRONTEND_LIST = (
    Path(__file__).resolve().parents[2] / "frontend/src/components/common/useDangerConfirm.tsx"
)


def _on_value(key):
    return {"cleanup_signs_removal_level": "signs", "duplicate_dialogue_mode": "auto"}.get(
        key, True
    )


def _off_value(key):
    return {"cleanup_signs_removal_level": "off", "duplicate_dialogue_mode": "ask"}.get(key, False)


def test_registry_equals_the_frontend_list():
    if not FRONTEND_LIST.exists():
        pytest.skip("frontend not checked out")
    block = re.search(r"DANGER_SETTING_KEYS = \[(.*?)\] as const", FRONTEND_LIST.read_text(), re.S)
    assert block, "DANGER_SETTING_KEYS not found"
    frontend = set(re.findall(r"'([a-z_]+)'", block.group(1)))
    assert frontend == set(risk_gate.DESTRUCTIVE_SETTINGS)


def test_every_registered_key_is_a_real_setting():
    from config_settings import Settings

    settings = Settings()
    assert all(hasattr(settings, key) for key in KEYS)


@pytest.mark.parametrize("key", KEYS)
def test_switching_on_without_the_flag_is_refused(client, key):
    resp = client.put(CONFIG, json={key: _on_value(key)})
    assert resp.status_code == 409
    body = resp.get_json()
    assert body["code"] == "risk_ack_required" and body["setting"] == key
    assert "OWN RISK" in body["warning"]
    assert body["examples_url"] == f"/api/v1/automation/examples?kind={key}"
    # nothing was stored
    assert client.put(CONFIG, json={key: _off_value(key)}).status_code == 200


@pytest.mark.parametrize("key", KEYS)
def test_a_string_true_does_not_count_as_acknowledgement(client, key):
    resp = client.put(CONFIG, json={key: _on_value(key), "acknowledge_risk": "true"})
    assert resp.status_code == 409


@pytest.mark.parametrize("key", ["auto_process_hi_removal", "cleanup_signs_removal_level"])
def test_with_the_flag_it_saves_and_unchanged_or_off_never_asks(client, key):
    on, off = _on_value(key), _off_value(key)
    saved = client.put(CONFIG, json={key: on, "acknowledge_risk": True})
    assert saved.status_code == 200 and key in saved.get_json()["updated_keys"]
    assert "acknowledge_risk" not in saved.get_json()["updated_keys"]
    # a value that stays on, and other keys next to it
    assert client.put(CONFIG, json={key: on}).status_code == 200
    assert client.put(CONFIG, json={key: on, "log_level": "INFO"}).status_code == 200
    # off needs nothing, and so does off while already off
    assert client.put(CONFIG, json={key: off}).status_code == 200
    assert client.put(CONFIG, json={key: off}).status_code == 200
    # on again asks again
    assert client.put(CONFIG, json={key: on}).status_code == 409


def test_flag_alone_is_no_config_value(client):
    assert client.put(CONFIG, json={"acknowledge_risk": True}).status_code == 400


def test_import_is_gated_too(client):
    assert (
        client.post("/api/v1/config/import", json={"auto_repair_enabled": True}).status_code == 409
    )
    ok = client.post(
        "/api/v1/config/import", json={"auto_repair_enabled": True, "acknowledge_risk": True}
    )
    assert ok.status_code == 200


# --- repair runs -----------------------------------------------------------------------------


def test_audio_cleanup_real_run_needs_the_flag(client):
    url = "/api/v1/repair/audio-cleanup/run"
    resp = client.post(url, json={"dry_run": False})
    assert resp.status_code == 409 and resp.get_json()["code"] == "risk_ack_required"
    assert resp.get_json()["setting"] == "audio_cleanup_allow_remove"
    # a dry run and a run with the flag get past the gate (the setting itself may still refuse)
    assert client.post(url, json={}).get_json().get("code") != "risk_ack_required"
    flagged = client.post(url, json={"dry_run": False, "acknowledge_risk": True})
    assert flagged.get_json().get("code") != "risk_ack_required"


def test_stream_sweep_removal_needs_the_flag_but_extract_and_dry_run_do_not(client):
    url = "/api/v1/repair/stream-sweep/run"
    resp = client.post(url, json={"remove": True, "dry_run": False})
    assert resp.status_code == 409 and resp.get_json()["code"] == "risk_ack_required"
    for body in (
        {"remove": True},  # dry run by default
        {"extract": True, "dry_run": False},  # adds files only
        {"remove": True, "dry_run": False, "acknowledge_risk": True},
    ):
        assert client.post(url, json=body).get_json().get("code") != "risk_ack_required"


def test_sign_cue_clean_needs_the_flag(client):
    url = "/api/v1/repair/sign-cues/clean"
    items = [{"path": "/x/a.srt", "positions": [1], "sha256": "0" * 64}]
    resp = client.post(url, json={"items": items})
    assert resp.status_code == 409 and resp.get_json()["code"] == "risk_ack_required"
    with patch("services.srt_sign_audit.clean_sidecars", return_value={"nothing": 1}) as clean:
        ok = client.post(url, json={"items": items, "acknowledge_risk": True})
    assert ok.status_code == 200
    clean.assert_called_once()


# --- examples --------------------------------------------------------------------------------

SRT = "1\n00:00:01,000 --> 00:00:02,000\n[door slams]\n\n2\n00:00:03,000 --> 00:00:04,000\nHello there.\n"


@pytest.fixture
def library(tmp_path, monkeypatch):
    video = tmp_path / "Show.S01E01.mkv"
    video.write_bytes(b"x")
    sidecar = tmp_path / "Show.S01E01.en.srt"
    sidecar.write_text(SRT, encoding="utf-8")
    monkeypatch.setattr("config.get_settings", lambda: _Settings(str(tmp_path)))
    lib = type("V", (), {"path": str(video)})
    monkeypatch.setattr("services.library_videos.iter_library_videos", lambda *a, **k: iter([lib]))
    automation_examples.clear_cache()
    yield tmp_path, sidecar
    automation_examples.clear_cache()


class _Settings:
    auto_process_common_fixes_config_json = ""
    auto_cleanup_keep_languages = "de"

    def __init__(self, media_path):
        self.media_path = media_path


def _snapshot(folder: Path):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()}


def test_hi_removal_example_is_real_and_writes_nothing(client, library):
    folder, _sidecar = library
    before = _snapshot(folder)
    resp = client.get("/api/v1/automation/examples?kind=auto_process_hi_removal")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["scanned"] == 1
    assert body["examples"] == [
        {"label": "Show.S01E01.en.srt", "before": "[door slams]", "after": "(line removed)"}
    ]
    assert _snapshot(folder) == before  # no backup, no rewrite
    assert not (folder / ".sublarr").exists()


def test_cleanup_after_extract_example_names_the_file_it_would_trash(client, library):
    body = client.get("/api/v1/automation/examples?kind=auto_cleanup_after_extract").get_json()
    assert [e["label"] for e in body["examples"]] == ["Show.S01E01.en.srt"]
    assert "trash" in body["examples"][0]["after"]


def test_empty_when_nothing_would_change(client, library):
    folder, sidecar = library
    sidecar.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n", encoding="utf-8")
    body = client.get("/api/v1/automation/examples?kind=auto_process_credit_removal").get_json()
    assert body["examples"] == [] and body["scanned"] == 1


def test_kinds_without_a_dry_run_answer_empty(client, library):
    for kind in ("upgrade_quarantine_sidecars", "auto_sync_after_download"):
        assert client.get(f"/api/v1/automation/examples?kind={kind}").get_json() == {
            "examples": [],
            "scanned": 0,
        }


def test_unknown_kind_and_bad_limit_are_400(client, library):
    assert client.get("/api/v1/automation/examples?kind=nope").status_code == 400
    url = "/api/v1/automation/examples?kind=auto_process_hi_removal&limit=x"
    assert client.get(url).status_code == 400


def test_scan_is_bounded_and_cached(tmp_path, monkeypatch):
    monkeypatch.setattr("config.get_settings", lambda: _Settings(str(tmp_path)))
    videos = []
    for n in range(automation_examples.MAX_FILES + 50):
        video = tmp_path / f"ep{n}.mkv"
        video.write_bytes(b"x")
        (tmp_path / f"ep{n}.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi.\n")
        videos.append(type("V", (), {"path": str(video)}))
    monkeypatch.setattr("services.library_videos.iter_library_videos", lambda *a, **k: iter(videos))
    automation_examples.clear_cache()
    first = automation_examples.compute("auto_process_hi_removal")
    assert first["examples"] == [] and first["scanned"] == automation_examples.MAX_FILES
    monkeypatch.setattr("services.library_videos.iter_library_videos", lambda *a, **k: iter([]))
    assert automation_examples.compute("auto_process_hi_removal") is first  # cache hit
    automation_examples.clear_cache()


def test_time_budget_stops_the_scan(tmp_path, monkeypatch):
    monkeypatch.setattr("config.get_settings", lambda: _Settings(str(tmp_path)))
    videos = []
    for n in range(5):
        video = tmp_path / f"ep{n}.mkv"
        video.write_bytes(b"x")
        (tmp_path / f"ep{n}.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi.\n")
        videos.append(type("V", (), {"path": str(video)}))
    monkeypatch.setattr("services.library_videos.iter_library_videos", lambda *a, **k: iter(videos))
    monkeypatch.setattr(automation_examples, "TIME_BUDGET_S", -1.0)
    automation_examples.clear_cache()
    assert automation_examples.compute("auto_process_hi_removal")["scanned"] == 0
    automation_examples.clear_cache()
