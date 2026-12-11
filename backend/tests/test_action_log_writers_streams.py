"""Container rewrites (stream sweep, audio cleanup, foreign tracks) record one row per
video with the container backup as undo (package C)."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import audio_cleanup as ac
from services import embedded_sweep as sweep
from tests.test_audio_cleanup import _audio, _probe, allowed, item  # noqa: F401
from tests.test_embedded_sweep import _run, _two_track_plan, settings_on, video  # noqa: F401


@pytest.fixture
def spy():
    calls = []
    with patch(
        "services.action_log.record_action",
        side_effect=lambda action, **kw: calls.append((action, kw)),
    ):
        yield calls


def test_stream_sweep_records_stream_swept_with_the_backup(video, settings_on, spy):  # noqa: F811
    result, removed = _run(video, lambda: _two_track_plan(video))
    assert result.removed == 1
    action, kw = spy[-1]
    assert action == "stream_swept"
    assert kw["file_path"] == video
    assert kw["params"] == {"removed_subtitle_tracks": 1}
    assert [t["index"] for t in kw["details"]["removed"]] == [2]
    assert kw["details"]["removed"][0]["language"]  # says which subtitle went, not just how many
    assert kw["undo_kind"] == "remux_bak" and kw["undo_ref"] == "/bak"


def test_audio_cleanup_records_audio_cleaned_with_the_backup(item, allowed, spy):  # noqa: F811
    streams = [_audio(1, "jpn"), _audio(2, "fre"), _audio(3, "spa")]
    with (
        patch.object(ac.sweep, "_probe", _probe(*streams)),
        patch("remux.remove_audio_streams", return_value="/trash/x.bak"),
    ):
        assert ac.apply_plan(item, dry_run=False).removed == 2
    action, kw = spy[-1]
    assert action == "audio_cleaned"
    assert kw["params"] == {"count": 2}
    assert kw["undo_kind"] == "remux_bak" and kw["undo_ref"] == "/trash/x.bak"


def test_foreign_strip_row_keeps_undo_only_while_the_backup_exists(app_ctx, tmp_path):
    from db.models.activity import ActivityLog
    from extensions import db
    from services.foreign_tracks.sweep import _record_strip

    bak = tmp_path / f"ep.mkv.{int(time.time())}.bak"
    bak.write_bytes(b"x")
    verdicts = json.dumps(
        [
            {"index": 2, "language": "ja", "kind": "full", "keep": False},
            {"index": 3, "language": "ru", "kind": "full", "keep": False},
            {"index": 4, "language": "de", "kind": "full", "keep": True},
        ]
    )
    _record_strip(
        "/media/Show/ep.mkv",
        str(bak),
        SimpleNamespace(track_count=2, track_verdicts=verdicts),
        1000,
    )
    bak.unlink()
    _record_strip(
        "/media/Show/ep2.mkv",
        str(bak),
        SimpleNamespace(track_count=1, track_verdicts="not json"),
        10,
    )

    rows = db.session.query(ActivityLog).order_by(ActivityLog.id).all()
    assert [(r.action, r.summary_key) for r in rows] == [
        ("foreign_tracks_stripped", "foreign_tracks_stripped_n")
    ] * 2
    assert rows[0].undo_kind == "remux_bak" and rows[0].undo_ref == str(bak)
    assert rows[1].undo_kind is None
    # The row says which subtitles went, not only how many; a broken column leaves the list empty.
    assert [(t["index"], t["language"]) for t in json.loads(rows[0].details_json)["removed"]] == [
        (2, "ja"),
        (3, "ru"),
    ]
    assert json.loads(rows[1].details_json)["removed"] == []
