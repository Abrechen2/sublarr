"""Stream sweep API and job: preview is free, a real run needs the settings, scoping holds."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import embedded_sweep as sweep
from services import embedded_sweep_job as job
from services.foreign_tracks.select import TrackPolicy

URL = "/api/v1/repair/stream-sweep"


def _stream(index, codec, lang):
    return {
        "index": index,
        "codec_type": "subtitle",
        "codec_name": codec,
        "tags": {"language": lang},
        "disposition": {},
    }


def _rules():
    from config_language_data import _get_language_tags

    return sweep.KeepRules({"de"}, set(_get_language_tags("de")), False, TrackPolicy())


@pytest.fixture
def library(client, tmp_path):
    videos = []
    for n in range(3):
        path = tmp_path / f"ep{n}.mkv"
        path.write_bytes(b"x")
        videos.append(str(path))
    listing = {
        "|sonarr|5": [videos[0]],
        "second|sonarr|5": [videos[1]],
        "|sonarr|6": [videos[2]],
    }
    streams = {"streams": [_stream(2, "ass", "eng"), _stream(3, "ass", "ger")]}
    patches = [
        patch("services.library_videos.library_videos", return_value=listing),
        patch.object(sweep, "_probe", return_value=streams),
        patch.object(sweep, "resolve_rules", return_value=_rules()),
        patch("config.get_sonarr_instances", return_value=[{"name": "main"}, {"name": "second"}]),
        patch("services.instance_scope.default_instance_name", return_value="main"),
        patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()),
    ]
    for p in patches:
        p.start()
    job._state = job.JobState()
    yield videos
    for p in patches:
        p.stop()


@pytest.fixture
def settings_on(monkeypatch, tmp_path):
    s = SimpleNamespace(
        media_path=str(tmp_path),
        embedded_sweep_allow_extract=True,
        embedded_sweep_allow_remove=True,
        foreign_track_min_file_age_s=0,
        foreign_track_sweep_max_file_gb=0,
    )
    monkeypatch.setattr("config.get_settings", lambda: s)
    return s


def test_preview_reports_the_plan_and_counts(client, library):
    body = client.get(URL).get_json()
    assert body["total_videos"] == 3
    assert body["counts"]["remove"] == 3 and body["counts"]["extract"] == 3
    assert body["allow_extract"] is False and body["allow_remove"] is False
    assert isinstance(body["keep_languages"], list)
    track = body["videos"][0]["tracks"][0]
    assert track["language"] == "en" and track["action"] == "remove"


def test_preview_is_paged_and_capped(client, library):
    first = client.get(f"{URL}?limit=2").get_json()
    assert len(first["videos"]) == 2 and first["next_offset"] == 2
    second = client.get(f"{URL}?limit=2&offset=2").get_json()
    assert len(second["videos"]) == 1 and second["next_offset"] is None
    assert client.get(f"{URL}?limit=9999").get_json()["limit"] == 50


def test_preview_writes_nothing(client, library, tmp_path):
    before = sorted(p.name for p in tmp_path.iterdir())
    with (
        patch.object(sweep, "_extract_tracks") as extract,
        patch.object(sweep, "_remove_streams") as remove,
    ):
        client.get(URL)
    extract.assert_not_called()
    remove.assert_not_called()
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_preview_series_scope_respects_the_instance(client, library):
    main = client.get(f"{URL}?scope=series&series_id=5&instance=main").get_json()
    second = client.get(f"{URL}?scope=series&series_id=5&instance=second").get_json()
    assert [v["video"] for v in main["videos"]] == [library[0]]
    assert [v["video"] for v in second["videos"]] == [library[1]]


def test_preview_rejects_bad_scope(client, library):
    assert client.get(f"{URL}?scope=series").status_code == 400
    assert client.get(f"{URL}?scope=video").status_code == 400
    assert client.get(f"{URL}?scope=nonsense").status_code == 400


def test_run_defaults_to_a_dry_run_and_changes_nothing(client, library, settings_on):
    with (
        patch.object(sweep, "_extract_tracks") as extract,
        patch.object(sweep, "_remove_streams") as remove,
    ):
        resp = client.post(f"{URL}/run", json={"extract": True, "remove": True})
        status = client.get(f"{URL}/status").get_json()
    assert resp.status_code == 202 and resp.get_json()["dry_run"] is True
    extract.assert_not_called()
    remove.assert_not_called()
    assert status["done"] == 3 and status["dry_run"] is True and status["running"] is False


def test_real_run_is_refused_while_the_settings_are_off(client, library, monkeypatch):
    s = SimpleNamespace(embedded_sweep_allow_extract=False, embedded_sweep_allow_remove=False)
    monkeypatch.setattr("config.get_settings", lambda: s)
    with patch.object(sweep, "_remove_streams") as remove, patch.object(sweep, "_extract_tracks"):
        extract = client.post(f"{URL}/run", json={"extract": True, "dry_run": False})
        removal = client.post(
            f"{URL}/run", json={"remove": True, "dry_run": False, "acknowledge_risk": True}
        )
    assert extract.status_code == 409 and extract.get_json()["code"] == "extract_disabled"
    assert removal.status_code == 409 and removal.get_json()["code"] == "remove_disabled"
    remove.assert_not_called()
    assert job.get_state()["done"] == 0


def test_run_needs_an_action(client, library, settings_on):
    assert client.post(f"{URL}/run", json={"dry_run": False}).status_code == 400


def test_real_run_extracts_and_reports_progress(client, library, settings_on, monkeypatch):
    monkeypatch.setattr(job, "THROTTLE_S", 0)
    with (
        patch.object(sweep, "_extract_tracks", return_value=2),
        patch.object(sweep, "is_being_written", return_value=False),
    ):
        resp = client.post(f"{URL}/run", json={"extract": True, "dry_run": False, "limit": 2})
        status = client.get(f"{URL}/status").get_json()
    assert resp.status_code == 202
    assert status["total"] == 2 and status["done"] == 2 and status["extracted"] == 4
    assert status["recent"][0]["status"] == "ok"


def test_run_is_instance_scoped(client, library, settings_on):
    resp = client.post(
        f"{URL}/run",
        json={"scope": "series", "series_id": 5, "instance": "second", "extract": True},
    )
    assert resp.status_code == 202 and resp.get_json()["total"] == 1
    assert job.get_state()["recent"][0]["file"] == library[1]


def _real_runs(monkeypatch):
    monkeypatch.setattr(job, "THROTTLE_S", 0)
    return (
        patch.object(sweep, "_extract_tracks", return_value=0),
        patch.object(sweep, "is_being_written", return_value=False),
    )


def test_a_run_cut_short_by_its_limit_is_not_finished(client, library, settings_on, monkeypatch):
    """Review 5 #3: 'whole library' with a limit must go on, not start over or stop."""
    body = {"extract": True, "dry_run": False, "limit": 1, "resume": True}
    done = []
    a, b = _real_runs(monkeypatch)
    with a, b:
        for expected_remaining in (2, 1, 0):
            resp = client.post(f"{URL}/run", json=body)
            assert resp.get_json()["remaining"] == expected_remaining
            state = job.get_state()
            assert state["total"] == 1 and state["remaining"] == expected_remaining
            done.append(state["last_file"])
        # the list is exhausted: the next run starts over
        client.post(f"{URL}/run", json=body)
        done.append(job.get_state()["last_file"])
    assert done == [*sorted(library), sorted(library)[0]]


def test_the_limit_counts_behind_the_cursor(client, library, settings_on, monkeypatch):
    a, b = _real_runs(monkeypatch)
    with a, b:
        client.post(f"{URL}/run", json={"extract": True, "dry_run": False, "limit": 1})
        resp = client.post(
            f"{URL}/run", json={"extract": True, "dry_run": False, "limit": 5, "resume": True}
        )
    assert resp.get_json()["total"] == 2 and resp.get_json()["remaining"] == 0


def test_a_cancelled_run_keeps_its_cursor_for_the_resume(client, library, settings_on, monkeypatch):
    body = {"extract": True, "dry_run": False, "resume": True}
    a, b = _real_runs(monkeypatch)

    def cancel_after_first(item, **kw):
        job._state.cancel_requested = True
        return sweep.VideoResult(video=item["file_path"])

    with a, b:
        with patch.object(sweep, "apply_plan", side_effect=cancel_after_first):
            client.post(f"{URL}/run", json=body)
        assert job.get_state()["done"] == 1 and job.get_state()["remaining"] == 2
        resp = client.post(f"{URL}/run", json=body)
    assert resp.get_json()["total"] == 2


def test_a_dry_run_reports_the_plan_and_moves_no_cursor(client, library, settings_on):
    """Review 5 #13: the dry run shows what would happen, per track."""
    client.post(f"{URL}/run", json={"extract": True, "remove": True, "limit": 2})
    state = client.get(f"{URL}/status").get_json()
    assert state["dry_run"] is True and state["remaining"] == 1
    assert state["planned"]["remove"] == 2 and state["planned"]["extract"] == 2
    assert [t["action"] for t in state["recent"][0]["tracks"]] == ["remove", "extract"]
    assert job._saved_cursor({"type": "all"}, True, True) == ""


def test_a_second_run_is_refused_while_one_runs(client, library, settings_on):
    job._state = job.JobState(running=True)
    resp = client.post(f"{URL}/run", json={"extract": True})
    assert resp.status_code == 409 and resp.get_json()["code"] == "busy"


def test_a_cursor_behind_the_whole_library_starts_a_new_pass(
    client, library, settings_on, monkeypatch
):
    """Videos added before an old cursor must not be skipped forever."""
    a, b = _real_runs(monkeypatch)
    monkeypatch.setattr(job, "_saved_cursor", lambda *_a: "/zzz/after-everything.mkv")
    with a, b:
        resp = client.post(
            f"{URL}/run", json={"extract": True, "dry_run": False, "limit": 5, "resume": True}
        )
    assert resp.get_json()["total"] == len(library)
