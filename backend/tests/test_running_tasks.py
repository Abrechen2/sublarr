"""GET /api/v1/system/running: every background run that is active right now."""

import threading

from flask import Flask


def _tasks(client) -> dict:
    response = client.get("/api/v1/system/running")
    assert response.status_code == 200
    tasks = response.get_json()["tasks"]
    ids = [t["id"] for t in tasks]
    assert len(ids) == len(set(ids)), f"listed twice: {ids}"
    return {t["id"]: t for t in tasks}


def test_nothing_running_is_an_empty_list(client):
    assert _tasks(client) == {}


def test_repair_job_reports_progress(client, monkeypatch):
    from services import embedded_sweep_job as job

    monkeypatch.setattr(
        job, "_state", job.JobState(running=True, dry_run=False, done=3, total=10, started_at="t0")
    )

    assert _tasks(client)["stream_sweep"] == {
        "id": "stream_sweep",
        "done": 3,
        "total": 10,
        "started_at": "t0",
        "dry_run": False,
        "trigger": None,
    }


def test_audit_job_and_batch_states_are_listed(client, monkeypatch):
    from routes.batch_state import _batch_extract_state
    from services import audit_jobs

    monkeypatch.setattr(audit_jobs.sign_cues, "_progress", audit_jobs._Progress(running=True))
    monkeypatch.setitem(_batch_extract_state, "running", True)
    monkeypatch.setitem(_batch_extract_state, "processed", 2)
    monkeypatch.setitem(_batch_extract_state, "total", 5)

    tasks = _tasks(client)

    assert tasks["sign_cues"]["total"] is None  # not known yet, not "0 of 0"
    assert (tasks["batch_extract"]["done"], tasks["batch_extract"]["total"]) == (2, 5)


def test_scheduler_run_is_listed_until_its_worker_ends(client):
    """Also after the wrapper stopped waiting: the work is still going on."""
    from apscheduler.triggers.interval import IntervalTrigger

    from services.scheduler.core import JobSpec
    from services.scheduler.ticks import _tick_wrapper

    release, inside = threading.Event(), threading.Event()

    def work():
        inside.set()
        release.wait(10)

    spec = JobSpec(
        id="subtitle_automation",
        func=work,
        default_trigger=IntervalTrigger(hours=1),
        timeout_s=1,
        cancel_grace_s=1,
        owner_module="tests",
        description="",
    )
    wrapper = threading.Thread(target=_tick_wrapper(Flask(__name__), spec))
    wrapper.start()
    try:
        assert inside.wait(5)
        assert _tasks(client)["subtitle_automation"]["started_at"]
        wrapper.join(10)  # timed out and abandoned
        assert "subtitle_automation" in _tasks(client)
    finally:
        release.set()
        wrapper.join(10)
    for _ in range(100):
        if "subtitle_automation" not in _tasks(client):
            break
        threading.Event().wait(0.05)
    assert "subtitle_automation" not in _tasks(client)


def test_runs_say_whether_a_person_or_the_schedule_started_them(client, monkeypatch):
    """The Activity page shows "Manual" or "Automatic" on each running card."""
    from datetime import UTC, datetime

    from routes.batch_state import wanted_batch_state
    from services.scheduler import ticks

    monkeypatch.setitem(wanted_batch_state, "running", True)
    monkeypatch.setattr(ticks, "active_runs", lambda: {"wanted_search": datetime.now(UTC)})

    tasks = _tasks(client)

    assert tasks["batch_search"]["trigger"] == "manual"
    assert tasks["wanted_search"]["trigger"] == "auto"


def test_live_media_and_progress_are_scoped_to_the_worker(client, monkeypatch):
    from datetime import UTC, datetime

    from db import jobs
    from services import live_activity
    from services.scheduler import ticks

    path = "/private/North (2025)/Season 1/North - S01E02.mkv"
    monkeypatch.setattr(ticks, "active_runs", lambda: {"wanted_search": datetime.now(UTC)})
    monkeypatch.setattr(
        jobs, "get_jobs", lambda **kw: {"total": 1, "data": [{"id": "j", "file_path": path}]}
    )
    with live_activity.track("wanted_search", path, target="de"):
        live_activity.update(stage="ASS")
        with live_activity.track("translation", path, job_id="j"):
            live_activity.update(
                source="en", target="de", backend="ollama", model="local", done=7, total=20
            )
            data = _tasks(client)
            assert "/private" not in str(data)
            assert data["wanted_search"]["trigger"] == "auto"
            search = data["wanted_search"]["items"][0]
            assert search["season_episode"] == "S01E02" and search["stage"] == "ASS"
            translated = data["translation"]["items"][0]
            assert "North" in translated["series_title"]
            assert (translated["source"], translated["target"], translated["model"]) == (
                "en",
                "de",
                "local",
            )
            assert (translated["done"], translated["total"]) == (7, 20)
        with live_activity.downloading("example"):
            assert _tasks(client)["wanted_search"]["items"][0]["provider"] == "example"
        assert "provider" not in _tasks(client)["wanted_search"]["items"][0]
        assert not live_activity.snapshot("translation")
        assert "done" not in _tasks(client)["translation"]["items"][0]
    assert "items" not in _tasks(client)["wanted_search"]


def test_partial_results_never_look_like_an_idle_server(client, monkeypatch):
    from routes.system import running, waiting

    def broken(*args):
        raise RuntimeError("offline")

    monkeypatch.setattr(running, "_translations", broken)
    monkeypatch.setattr(running, "_undos", lambda: [{"id": "action_undo"}])
    monkeypatch.setattr(waiting, "_automation", broken)
    monkeypatch.setattr(waiting, "_batches", lambda: [{"id": "batch_search"}])

    response = client.get("/api/v1/system/running").get_json()
    assert response["partial"]
    assert {"id": "action_undo"} in response["tasks"]
    queue = client.get("/api/v1/system/waiting").get_json()
    assert queue["partial"]
    assert queue["batches"] == [{"id": "batch_search"}]
