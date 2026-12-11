"""Trash moves, restores and purges record themselves in the action log (package C)."""

from __future__ import annotations

import json
import os

import pytest


@pytest.fixture
def media(temp_db, tmp_path):
    os.environ["SUBLARR_MEDIA_PATH"] = str(tmp_path)
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    with app.test_client() as c, app.app_context():
        yield c, tmp_path
    del os.environ["SUBLARR_MEDIA_PATH"]
    reload_settings()


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _sidecars(tmp_path, *names):
    folder = tmp_path / "Frieren" / "Season 01"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Frieren - S01E02.mkv").write_bytes(b"v")
    paths = []
    for name in names:
        p = folder / name
        p.write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n")
        paths.append(str(p))
    return paths


def test_one_file_one_row_with_the_batch_undo(media):
    client, tmp = media
    (path,) = _sidecars(tmp, "Frieren - S01E02.de.srt")
    rv = client.delete("/api/v1/library/subtitles", json={"paths": [path]})
    batch_id = rv.get_json()["batch_id"]

    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert (row.action, row.summary_key, row.file_path) == ("trashed", "trashed", path)
    assert row.language == "de"
    assert row.subject_title == "Frieren"
    assert row.undo_kind == "trash_batch"
    assert row.undo_ref == batch_id
    assert row.undo_expires_at is not None


def test_several_files_share_one_counted_row(media):
    client, tmp = media
    paths = _sidecars(tmp, "Frieren - S01E02.de.srt", "Frieren - S01E02.en.srt")
    client.delete("/api/v1/library/subtitles", json={"paths": paths})
    rows = _rows()
    assert len(rows) == 1
    assert rows[0].summary_key == "trashed_n"
    assert json.loads(rows[0].params_json) == {"count": 2, "failed": 0}


def test_restore_and_purge_record_rows(media):
    client, tmp = media
    paths = _sidecars(tmp, "Frieren - S01E02.de.srt", "Frieren - S01E02.en.srt")
    batch = client.delete("/api/v1/library/subtitles", json={"paths": paths[:1]}).get_json()
    client.post(f"/api/v1/library/trash/{batch['batch_id']}/restore")
    batch2 = client.delete("/api/v1/library/subtitles", json={"paths": paths[1:]}).get_json()
    client.delete(f"/api/v1/library/trash/{batch2['batch_id']}")

    actions = [(r.action, r.summary_key) for r in _rows()]
    assert actions == [
        ("trashed", "trashed"),
        ("trash_restored", "trash_restored_n"),
        ("trashed", "trashed"),
        ("trash_purged", "trash_purged_n"),
    ]
    restored = _rows()[1]
    assert json.loads(restored.params_json) == {"count": 1, "failed": 0}
    assert restored.undo_kind is None


def test_auto_purge_writes_one_summary_row(media):
    from datetime import UTC, datetime, timedelta

    from routes.subtitles.helpers import _auto_purge_old_trash
    from services.sidecar_trash import get_batch_dir

    _client, tmp = media
    for n in range(2):
        batch_dir = get_batch_dir(str(tmp), f"old{n}")
        os.makedirs(batch_dir)
        old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
        with open(os.path.join(batch_dir, "manifest.json"), "w") as f:
            json.dump({"batch_id": f"old{n}", "created_at": old, "files": []}, f)

    assert _auto_purge_old_trash(str(tmp), 30) == 2
    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [("trash_purged", "trash_auto_purged")]
    assert json.loads(rows[0].params_json) == {"batches": 2, "retention_days": 30}


def test_wanted_sidecar_cleanup_writes_one_row(media):
    from services.wanted_sidecar_cleanup import cleanup_wanted_sidecars

    _client, tmp = media
    paths = _sidecars(tmp, "Frieren - S01E02.de.srt", "Frieren - S01E02.fr.srt")
    video = str(tmp / "Frieren" / "Season 01" / "Frieren - S01E02.mkv")
    items = [{"file_path": video, "target_language": "de"}]

    dry = cleanup_wanted_sidecars(items, dry_run=True, media_path=str(tmp))
    assert _rows() == [] and dry["deleted"]

    result = cleanup_wanted_sidecars(items, dry_run=False, media_path=str(tmp))
    assert result["deleted"] == [paths[1]]
    rows = _rows()
    assert len(rows) == 1
    assert rows[0].summary_key == "wanted_sidecars_trashed"
    assert rows[0].undo_kind == "trash_batch"
    assert rows[0].undo_ref == result["batch_id"]
