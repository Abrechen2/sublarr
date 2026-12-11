"""An accepted sync records one ``synced`` row; rejected or failed attempts none (package C)."""

from __future__ import annotations

import json


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _sub_with_bak(tmp_path):
    from services.subtitle_restore import create_or_get_bak

    folder = tmp_path / "Frieren" / "Season 01"
    folder.mkdir(parents=True)
    sub = folder / "Frieren - S01E02.de.ass"
    sub.write_text("x", encoding="utf-8")
    bak = create_or_get_bak(str(sub))
    return str(sub), str(folder / "Frieren - S01E02.mkv"), bak


def test_ok_sync_records_synced_with_the_bak(app_ctx, tmp_path):
    from services.sync_engines.events import write_sync_job_run

    sub, video, bak = _sub_with_bak(tmp_path)
    write_sync_job_run("ffsubsync", "ok", -1200, 900, sub, video)

    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "synced"
    assert row.summary_key == "synced_offset"
    assert json.loads(row.params_json) == {"engine": "ffsubsync", "offset_ms": -1200}
    assert row.language == "de"
    assert row.subject_title == "Frieren"
    assert row.undo_kind == "sub_bak"
    assert row.undo_ref == bak


def test_rejected_and_failed_attempts_record_nothing(app_ctx, tmp_path):
    from services.sync_engines.events import write_sync_job_run

    sub, video, _ = _sub_with_bak(tmp_path)
    for status in ("skipped", "error", "insanity_reject", "failure", "rejected"):
        write_sync_job_run("alass", status, None, 10, sub, video, reason="x")
    assert _rows() == []


def test_alass_without_offset_uses_the_plain_summary(app_ctx, tmp_path):
    from services.sync_engines.events import write_sync_job_run

    sub, video, _ = _sub_with_bak(tmp_path)
    write_sync_job_run("alass", "ok", None, 10, sub, video)
    assert _rows()[0].summary_key == "synced"
