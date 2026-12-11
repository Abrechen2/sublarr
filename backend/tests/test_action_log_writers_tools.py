"""Editor and subtitle tools record what they changed in the action log (package C).

One row per save, with the sidecar's language, a summary key and the ``sub_bak``
undo reference of the backup the tool made before writing.
"""

from __future__ import annotations

import os

import pytest

SRT = (
    "1\n00:00:01,000 --> 00:00:03,000\n[MUSIC] Hello there\n\n"
    "2\n00:00:02,500 --> 00:00:04,000\nGoodbye World\n\n"
    "3\n00:00:05,000 --> 00:00:05,100\nShort\n"
)


@pytest.fixture
def client(temp_db, tmp_path):
    os.environ["SUBLARR_MEDIA_PATH"] = str(tmp_path)
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    with app.test_client() as c, app.app_context():
        yield c
    del os.environ["SUBLARR_MEDIA_PATH"]
    reload_settings()


@pytest.fixture
def sub(tmp_path):
    folder = tmp_path / "Frieren" / "Season 01"
    folder.mkdir(parents=True)
    path = folder / "Frieren - S01E02.de.srt"
    path.write_text(SRT, encoding="utf-8")
    return str(path)


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _assert_one(action: str, path: str, summary_key: str | None = None):
    rows = _rows()
    assert len(rows) == 1, [r.action for r in rows]
    row = rows[0]
    assert row.action == action
    assert row.file_path == path
    assert row.language == "de"
    assert row.triggered_by == "manual"
    assert row.subject_title == "Frieren"
    assert row.summary_key == (summary_key or action)
    assert row.undo_kind == "sub_bak"
    assert row.undo_ref and os.path.exists(row.undo_ref)
    assert row.undo_expires_at is not None
    return row


@pytest.mark.parametrize(
    ("endpoint", "payload", "action", "summary_key"),
    [
        ("/api/v1/tools/remove-hi", {}, "hi_removed", "hi_removed_n"),
        ("/api/v1/tools/remove-credits", {}, "credits_removed", "credits_removed_n"),
        ("/api/v1/tools/adjust-timing", {"offset_ms": 500}, "timing_adjusted", "timing_shifted"),
        ("/api/v1/tools/common-fixes", {"fixes": ["whitespace"]}, "common_fixes_applied", None),
        ("/api/v1/tools/overlap-fix", {}, "timing_adjusted", "overlaps_fixed"),
        ("/api/v1/tools/timing-normalize", {}, "timing_adjusted", "timing_normalized"),
        ("/api/v1/tools/merge-lines", {}, "edited", "lines_merged"),
        ("/api/v1/tools/split-lines", {"max_chars": 5}, "edited", "lines_split"),
        (
            "/api/v1/tools/advanced-sync",
            {"operation": "offset", "offset_ms": 250},
            "timing_adjusted",
            "timing_shifted",
        ),
        (
            "/api/v1/tools/advanced-sync",
            {"operation": "speed", "speed_factor": 1.1},
            "timing_adjusted",
            None,
        ),
        (
            "/api/v1/tools/health-fix",
            {"fixes": ["timing_overlaps"]},
            "health_fixed",
            None,
        ),
    ],
)
def test_tool_records_the_change(client, sub, endpoint, payload, action, summary_key):
    rv = client.post(endpoint, json={"file_path": sub, **payload})
    assert rv.status_code == 200, rv.get_json()
    _assert_one(action, sub, summary_key)


def test_editor_save_records_an_edit(client, sub):
    rv = client.put(
        "/api/v1/tools/content",
        json={"file_path": sub, "content": SRT + "\n", "last_modified": os.path.getmtime(sub)},
    )
    assert rv.status_code == 200, rv.get_json()
    row = _assert_one("edited", sub)
    assert row.undo_ref == rv.get_json()["backup_path"]


def test_counts_land_in_params(client, sub):
    import json

    rv = client.post("/api/v1/tools/adjust-timing", json={"file_path": sub, "offset_ms": -200})
    assert rv.status_code == 200
    params = json.loads(_rows()[0].params_json)
    assert params == {"offset_ms": -200, "count": 3}


def test_convert_records_the_new_file_without_undo(client, sub):
    rv = client.post("/api/v1/tools/convert", json={"file_path": sub, "target_format": "ass"})
    assert rv.status_code == 200, rv.get_json()
    rows = _rows()
    assert [r.action for r in rows] == ["converted"]
    assert rows[0].file_path == rv.get_json()["output_path"]
    assert rows[0].undo_kind is None


def test_a_failing_log_does_not_fail_the_tool(client, sub, monkeypatch):
    from db.repositories import activity

    def boom(self, **kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(activity.ActivityLogRepository, "insert", boom)
    rv = client.post("/api/v1/tools/remove-hi", json={"file_path": sub})
    assert rv.status_code == 200


def test_diff_apply_records_an_edit(client, tmp_path):
    from tests.test_diff_endpoint import MOD_ASS, ORIG_ASS

    folder = tmp_path / "Frieren" / "Season 01"
    folder.mkdir(parents=True)
    path = folder / "Frieren - S01E02.de.ass"
    path.write_text(MOD_ASS, encoding="utf-8")
    rv = client.post(
        "/api/v1/tools/diff/apply",
        json={
            "file_path": str(path),
            "last_modified": os.path.getmtime(path),
            "original": ORIG_ASS,
            "modified": MOD_ASS,
            "rejected_indices": [],
        },
    )
    assert rv.status_code == 200, rv.get_json()
    _assert_one("edited", str(path))
