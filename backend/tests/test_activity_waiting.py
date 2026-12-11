"""What is waiting and what just finished, for the Activity page's "Now" tab.

``GET /system/running`` only knows what runs this second. The automation
queue (extract, translate, sync, track cleanup) and queued translation jobs
were not readable anywhere outside the settings page counters, and the
translation list forgot every job the moment it finished.
"""

from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture
def client(temp_db):
    """Test client with an app context, so the helpers below can seed the DB."""
    from app import create_app

    app = create_app(testing=True)
    with app.test_client() as c, app.app_context():
        yield c


def _enqueue(file_path, *, task_type="sidecar_translate", lang="de", item=1):
    from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository

    return SubtitleAutomationQueueRepository().enqueue(
        wanted_item_id=item,
        file_path=file_path,
        target_language=lang,
        task_type=task_type,
        source_language="en",
    )


def _set_queue_state(entry_id, state, **extra):
    from db.models.core import SubtitleAutomationQueueEntry
    from extensions import db

    db.session.query(SubtitleAutomationQueueEntry).filter_by(id=entry_id).update(
        {"state": state, **extra}
    )
    db.session.commit()


def _job(file_path, status, *, minutes_ago=0, error=None):
    from db.jobs import create_job, update_job
    from db.models.core import Job
    from extensions import db

    job = create_job(file_path)
    if status != "queued":
        update_job(job["id"], status, error=error)
    when = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    db.session.query(Job).filter_by(id=job["id"]).update(
        {"created_at": when, "completed_at": when if status != "queued" else None}
    )
    db.session.commit()
    return job["id"]


class TestWaitingEndpoint:
    def test_empty(self, client):
        resp = client.get("/api/v1/system/waiting")

        assert resp.status_code == 200
        body = resp.get_json()
        assert body["automation"] == {"total": 0, "items": []}
        assert body["translations"] == {"total": 0, "items": []}
        assert body["batches"] == []

    def test_automation_queue_lists_waiting_rows_in_drain_order(self, client):
        translate = _enqueue("/media/Show A/Season 01/Show A - S01E01.en.ass", item=1)
        sync = _enqueue(
            "/media/Show B/Show B - S01E02.de.srt", task_type="auto_sync", lang="de", item=2
        )
        done = _enqueue("/media/Show C/ep.en.srt", item=3)
        _set_queue_state(done, "done")
        running = _enqueue("/media/Show D/ep.en.srt", item=4)
        _set_queue_state(running, "running")
        retry = _enqueue("/media/Show E/ep.en.srt", item=5)
        _set_queue_state(
            retry, "failed", next_retry_at=datetime.now(UTC) + timedelta(hours=1), attempt_count=2
        )

        body = client.get("/api/v1/system/waiting").get_json()["automation"]

        assert body["total"] == 3  # pending + failed waiting for a retry
        ids = [i["id"] for i in body["items"]]
        assert ids == [sync, translate, retry]  # syncs first, like the drain
        first = body["items"][1]
        assert first["task_type"] == "sidecar_translate"
        assert first["title"] == "Show A"
        assert first["file_name"] == "Show A - S01E01.en.ass"
        assert first["target_language"] == "de"
        assert first["source_language"] == "en"
        assert body["items"][2]["state"] == "failed"
        assert body["items"][2]["attempt_count"] == 2
        assert body["items"][2]["next_retry_at"]
        assert "file_path" not in first, "no absolute paths in a list endpoint"

    def test_automation_items_are_capped_but_total_is_not(self, client):
        for n in range(5):
            _enqueue(f"/media/Show/ep{n}.en.srt", item=n + 1)

        body = client.get("/api/v1/system/waiting?limit=2").get_json()["automation"]

        assert body["total"] == 5
        assert len(body["items"]) == 2

    def test_queued_translation_jobs_are_listed(self, client):
        _job("/media/Show/Season 2/ep.mkv", "queued")
        _job("/media/Show/ep2.mkv", "running")

        body = client.get("/api/v1/system/waiting").get_json()["translations"]

        assert body["total"] == 1
        assert body["items"][0]["file_name"] == "ep.mkv"
        assert body["items"][0]["title"] == "Show"

    def test_batch_runs_report_what_is_left(self, client, monkeypatch):
        from routes.batch_state import wanted_batch_state

        monkeypatch.setitem(wanted_batch_state, "running", True)
        monkeypatch.setitem(wanted_batch_state, "processed", 3)
        monkeypatch.setitem(wanted_batch_state, "total", 10)

        body = client.get("/api/v1/system/waiting").get_json()["batches"]

        assert body == [{"id": "batch_search", "remaining": 7, "total": 10}]


class TestRecentJobsEndpoint:
    def test_lists_finished_jobs_newest_first(self, client):
        old = _job("/media/Show/old.en.ass", "completed", minutes_ago=30)
        failed = _job("/media/Show/bad.en.ass", "failed", minutes_ago=5, error="LLM timeout")
        _job("/media/Show/now.en.ass", "running")
        _job("/media/Show/next.en.ass", "queued")

        resp = client.get("/api/v1/jobs/recent")

        assert resp.status_code == 200
        jobs = resp.get_json()["jobs"]
        assert [j["id"] for j in jobs] == [failed, old]
        assert jobs[0]["status"] == "failed"
        assert jobs[0]["error"] == "LLM timeout"
        assert jobs[0]["file_name"] == "bad.en.ass"
        assert jobs[0]["title"] == "Show"
        assert jobs[0]["completed_at"]

    def test_cancelled_jobs_count_as_finished(self, client):
        from db.jobs import cancel_job

        job_id = _job("/media/Show/x.en.ass", "queued")
        assert cancel_job(job_id)

        jobs = client.get("/api/v1/jobs/recent").get_json()["jobs"]

        assert [(j["id"], j["status"]) for j in jobs] == [(job_id, "cancelled")]

    def test_old_track_extract_rows_are_not_translations(self, client):
        """Rows the series track extraction wrote before it stopped using jobs."""
        _job("batch-extract: Show (12 Dateien)", "completed")
        real = _job("/media/Show/ep.en.ass", "completed", minutes_ago=1)

        jobs = client.get("/api/v1/jobs/recent").get_json()["jobs"]

        assert [j["id"] for j in jobs] == [real]

    def test_limit_defaults_to_20_and_is_capped(self, client):
        for n in range(25):
            _job(f"/media/Show/ep{n}.en.ass", "completed", minutes_ago=n)

        assert len(client.get("/api/v1/jobs/recent").get_json()["jobs"]) == 20
        assert len(client.get("/api/v1/jobs/recent?limit=500").get_json()["jobs"]) == 25


def _wanted(file_path, title, season_episode, item_type="episode"):
    from datetime import UTC, datetime

    from db.models.core import WantedItem
    from extensions import db

    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type=item_type,
            title=title,
            season_episode=season_episode,
            file_path=file_path,
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()


class TestSubjects:
    """Lists name the series and the episode, not the file."""

    def test_waiting_items_name_series_and_episode(self, client):
        path = "/media/Serien/Gachiakuta (2025)/Season 1/Gachiakuta - S01E15 - Clash.mkv"
        _wanted(path, "Gachiakuta", "S01E15")
        _enqueue(path, task_type="auto_sync")

        item = client.get("/api/v1/system/waiting").get_json()["automation"]["items"][0]

        assert item["series_title"] == "Gachiakuta"
        assert item["season_episode"] == "S01E15"
        assert item["kind"] == "episode"

    def test_unknown_files_fall_back_to_the_path(self, client):
        path = "/media/Serien/Hell's Paradise (2023)/Season 1/Hell's Paradise - S01E03 - Name.mkv"
        _enqueue(path)

        item = client.get("/api/v1/system/waiting").get_json()["automation"]["items"][0]

        assert item["series_title"] == "Hell's Paradise (2023)"
        assert item["season_episode"] == "S01E03"

    def test_a_movie_has_no_episode(self, client):
        path = "/media/Filme/Heat (1995)/Heat (1995).mkv"
        _wanted(path, "Heat", "", item_type="movie")
        _enqueue(path)

        item = client.get("/api/v1/system/waiting").get_json()["automation"]["items"][0]

        assert (item["series_title"], item["season_episode"], item["kind"]) == ("Heat", "", "movie")

    def test_recent_jobs_name_series_and_episode(self, client):
        path = "/media/Serien/Gachiakuta (2025)/Season 1/Gachiakuta - S01E15 - Clash.mkv"
        _wanted(path, "Gachiakuta", "S01E15")
        _job(path, "failed", error="No source subtitle found to translate from")

        job = client.get("/api/v1/jobs/recent").get_json()["jobs"][0]

        assert (job["series_title"], job["season_episode"]) == ("Gachiakuta", "S01E15")

    def test_waiting_items_carry_the_last_error(self, client):
        path = "/media/Serien/X (2020)/Season 1/X - S01E01.mkv"
        entry = _enqueue(path, task_type="auto_sync")
        entry_id = entry["id"] if isinstance(entry, dict) else entry
        _set_queue_state(
            entry_id,
            "failed",
            last_error="ffsubsync shift 9000ms exceeds sanity threshold 5000ms",
            next_retry_at=datetime.now(UTC) + timedelta(hours=1),
        )

        item = client.get("/api/v1/system/waiting").get_json()["automation"]["items"][0]

        assert "ffsubsync" in item["error"]
