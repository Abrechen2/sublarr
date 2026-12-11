"""A scheduler run keeps what the job reported ("12 found") in result_json."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from apscheduler.triggers.interval import IntervalTrigger

from services.scheduler import JobSpec, _tick_wrapper
from services.scheduler.results import summarize_job_result


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, None),
        ("done", None),
        (7, {"count": 7}),
        (0, {"count": 0}),
        ({"found": 12, "failed": 1}, {"found": 12, "failed": 1}),
        # Non-numbers, flags and nested values are dropped, not stringified.
        ({"found": 3, "enabled": True, "error": "x", "nested": {"a": 1}}, {"found": 3}),
        ({"enabled": False}, None),
        ({"duration_seconds": 1.25}, {"duration_seconds": 1.25}),
    ],
)
def test_summarize_job_result(value, expected):
    assert summarize_job_result(value) == expected


def test_summarize_caps_keys_and_key_length():
    big = {f"k{i}": i for i in range(40)}
    big["x" * 100] = 1
    out = summarize_job_result(big)
    assert out is not None
    assert len(out) <= 16
    assert all(len(k) <= 40 for k in out)


@pytest.fixture
def flask_app(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_DB_PATH", str(tmp_path / "app.db"))
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    from extensions import db as sa_db

    with app.app_context():
        sa_db.create_all()
    yield app


def _run(flask_app, fn):
    from db.models.scheduler import JobRun
    from extensions import db

    spec = JobSpec(
        id="result_job", func=fn, default_trigger=IntervalTrigger(seconds=60), timeout_s=5
    )
    _tick_wrapper(flask_app, spec, triggered_by="schedule")()
    with flask_app.app_context():
        rows = db.session.query(JobRun).filter_by(job_id="result_job").all()
        assert len(rows) == 1
        return rows[0].result_json


def test_tick_wrapper_stores_the_returned_counts(flask_app):
    raw = _run(flask_app, lambda: {"processed": 20, "found": 12, "error": None})
    assert json.loads(raw) == {"processed": 20, "found": 12}


def test_tick_wrapper_stores_nothing_for_a_job_without_result(flask_app):
    assert _run(flask_app, lambda: None) is None


def test_tick_wrapper_stores_nothing_for_a_failed_job(flask_app):
    def boom():
        raise RuntimeError("x")

    assert _run(flask_app, boom) is None


def test_wanted_ticks_return_their_summary(monkeypatch):
    from services import wanted_scanner, wanted_scanner_scheduler

    scanner = MagicMock()
    scanner.scan_all.return_value = {"added": 3, "updated": 1, "removed": 0}
    scanner.search_all.return_value = {"processed": 9, "found": 4, "failed": 1}
    monkeypatch.setattr(wanted_scanner, "get_scanner", lambda: scanner)

    assert wanted_scanner_scheduler.wanted_scanner_tick() == {
        "added": 3,
        "updated": 1,
        "removed": 0,
    }
    assert wanted_scanner_scheduler.wanted_search_tick()["found"] == 4


def test_upgrade_and_reseek_ticks_return_their_summary(monkeypatch):
    import upgrade_scheduler
    from services import mt_reseek

    monkeypatch.setattr(upgrade_scheduler, "_execute_scan", lambda: {"queued": 2, "skipped": 5})
    monkeypatch.setattr(mt_reseek, "_reseek", lambda: {"searched": 4, "found": 1, "skipped": 0})

    assert upgrade_scheduler.upgrade_tick() == {"queued": 2, "skipped": 5}
    assert mt_reseek.mt_reseek_tick()["found"] == 1
