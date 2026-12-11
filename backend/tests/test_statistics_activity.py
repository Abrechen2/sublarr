"""Statistics from the action log and the scheduler run history."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from db.models.activity import ActivityLog
from db.models.scheduler import JobRun
from extensions import db
from services import statistics_activity as sa_stats


def _action(
    action,
    *,
    days_ago=1,
    event_type="other",
    status="success",
    trigger=None,
    job_id=None,
):
    db.session.add(
        ActivityLog(
            event_type=event_type,
            action=action,
            status=status,
            triggered_by=trigger,
            job_id=job_id,
            created_at=datetime.now(UTC) - timedelta(days=days_ago),
        )
    )


def _run(job_id, *, status="ok", result=None, days_ago=1, duration_ms=1000, raw=None):
    started = datetime.now(UTC) - timedelta(days=days_ago)
    db.session.add(
        JobRun(
            job_id=job_id,
            started_at=started,
            finished_at=started + timedelta(milliseconds=duration_ms),
            duration_ms=duration_ms,
            status=status,
            triggered_by="schedule",
            result_json=raw if raw is not None else (json.dumps(result) if result else None),
        )
    )


def test_action_stats_by_group_action_and_trigger(app_ctx):
    _action("downloaded", event_type="download", trigger="schedule", job_id="wanted_search")
    _action("downloaded", event_type="download", trigger="manual")
    _action("downloaded", event_type="download", trigger="schedule", status="failed")
    _action("hi_removed", event_type="cleanup", trigger="automation")
    _action("translated", event_type="translate", trigger="webhook")
    _action("translated", days_ago=20, event_type="translate")  # outside 7d
    db.session.commit()

    s = sa_stats.get_action_stats("7d")
    assert s["total"] == 5
    assert s["failed"] == 1
    assert s["by_group"] == {"download": 3, "cleanup": 1, "translation": 1}
    assert s["by_trigger"] == {"schedule": 2, "manual": 1, "automation": 1, "webhook": 1}

    downloaded = next(a for a in s["by_action"] if a["action"] == "downloaded")
    assert downloaded == {
        "action": "downloaded",
        "group": "download",
        "legacy": False,
        "count": 3,
        "failed": 1,
        "triggers": {"schedule": 2, "manual": 1},
    }
    assert s["by_action"][0]["action"] == "downloaded"  # sorted by count
    assert s["by_job"] == {"wanted_search": 1}

    assert sa_stats.get_action_stats("all")["total"] == 6


def test_old_rows_without_action_never_crash(app_ctx):
    # Rows from before the action column: no action, no trigger.
    _action(None, event_type="download")
    _action(None, event_type="cleanup")
    _action(None, event_type="something_odd")
    _action("made_up_action", event_type="other")
    db.session.commit()

    s = sa_stats.get_action_stats("7d")
    assert s["total"] == 4
    assert s["by_trigger"] == {"unknown": 4}
    by_action = {a["action"]: a for a in s["by_action"]}
    # A legacy type with a known action maps to it ...
    assert by_action["downloaded"]["group"] == "download"
    # ... one without keeps its old type, in its old group when there is one.
    assert by_action["cleanup"] == {**by_action["cleanup"], "group": "cleanup", "legacy": True}
    assert by_action["something_odd"]["group"] == "other"
    assert by_action["something_odd"]["legacy"] is True
    # An unknown new-style action lands in "other".
    assert by_action["made_up_action"]["group"] == "other"


def test_action_daily_series_per_group(app_ctx):
    _action("downloaded", days_ago=0, event_type="download")
    _action("downloaded", days_ago=0, event_type="download")
    _action("synced", days_ago=2, event_type="sync")
    db.session.commit()

    d = sa_stats.get_action_stats("7d")["daily"]
    # Every day of the range up to today, gaps filled with zero.
    assert d["dates"][-1] == datetime.now(UTC).date().isoformat()
    assert len(d["dates"]) == 8
    assert d["groups"]["download"][-1] == 2
    assert d["groups"]["sync"][-3] == 1
    assert sum(d["groups"]["download"]) == 2


def test_job_stats_counts_results_and_last_run(app_ctx):
    _run("wanted_search", result={"processed": 10, "found": 4}, days_ago=2)
    _run("wanted_search", result={"processed": 6, "found": 2, "total": 50}, days_ago=1)
    _run("wanted_search", status="error", days_ago=1, duration_ms=3000)
    _run("upgrade_scan", status="skipped_overlap", duration_ms=0)
    _run("stats_rollup", raw="{not json")  # unreadable result is ignored
    _run("wanted_search", result={"found": 99}, days_ago=30)  # outside 7d
    db.session.commit()

    jobs = {j["job_id"]: j for j in sa_stats.get_job_stats("7d")["jobs"]}
    ws = jobs["wanted_search"]
    assert ws["runs"] == 3
    assert ws["ok"] == 2
    assert ws["failed"] == 1
    assert ws["skipped"] == 0
    assert ws["avg_duration_ms"] == round((1000 + 1000 + 3000) / 3)
    # "total" is a snapshot, not something the run did: never summed.
    assert ws["result_totals"] == {"processed": 16, "found": 6}
    assert ws["last_result"] == {"processed": 6, "found": 2, "total": 50}
    assert ws["last_status"] in ("ok", "error")
    assert ws["last_started_at"]

    assert jobs["upgrade_scan"]["skipped"] == 1
    assert jobs["upgrade_scan"]["failed"] == 0
    assert jobs["stats_rollup"]["last_result"] is None
    assert jobs["stats_rollup"]["result_totals"] == {}


def test_job_stats_last_result_is_the_newest_ok_run(app_ctx):
    _run("wanted_search", result={"found": 1}, days_ago=3)
    _run("wanted_search", result={"found": 7}, days_ago=1)
    _run("wanted_search", status="error", days_ago=0)
    db.session.commit()

    ws = sa_stats.get_job_stats("7d")["jobs"][0]
    assert ws["last_status"] == "error"
    assert ws["last_result"] == {"found": 7}
