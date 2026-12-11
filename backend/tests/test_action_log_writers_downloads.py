"""Every saved subtitle records one row named after where it came from (package C)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _record(**kw):
    import db.providers as prov

    args = {
        "provider_name": "jimaku",
        "subtitle_id": "1",
        "language": "de",
        "fmt": "ass",
        "file_path": "/media/tv/Frieren/Season 01/Frieren - S01E02.de.ass",
        "score": 88,
        **kw,
    }
    with patch("db.providers._get_repo"):
        prov.record_subtitle_download(**args)


@pytest.mark.parametrize(
    ("kw", "action"),
    [
        ({}, "downloaded"),
        ({"source": "manual"}, "uploaded"),
        ({"source": "whisper"}, "transcribed"),
        ({"source": "combined"}, "combined"),
        ({"upgraded_from_id": 5}, "upgraded"),
    ],
)
def test_source_decides_the_action(app_ctx, kw, action):
    _record(**kw)
    rows = _rows()
    assert [r.action for r in rows] == [action]
    assert rows[0].language == "de"
    assert rows[0].subject_title == "Frieren"
    assert json.loads(rows[0].params_json) == {"provider": "jimaku", "score": 88}


def test_an_upgrade_points_at_the_bak_of_the_replaced_file(app_ctx, tmp_path):
    from services.subtitle_restore import create_or_get_bak

    sub = tmp_path / "Show - S01E01.de.ass"
    sub.write_text("old")
    bak = create_or_get_bak(str(sub))
    _record(file_path=str(sub), upgraded_from_id=3)
    row = _rows()[0]
    assert row.undo_kind == "sub_bak" and row.undo_ref == bak
