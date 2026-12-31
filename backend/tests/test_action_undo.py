"""POST /api/v1/activity/<id>/undo — refusals, sub_bak and db reverts (docs/ACTION_LOG.md).

Every file test works on real files in a temporary media folder: the action
changes the file, keeps a real backup and records the row; the undo must put
the earlier content back, or refuse and leave everything as it was.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import pytest

_ORIGINAL = "1\n00:00:01,000 --> 00:00:02,000\n[MUSIC] Hallo\n"
_CHANGED = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
_NEWER = "1\n00:00:01,000 --> 00:00:02,000\nHallo, neu gespeichert\n"


@pytest.fixture
def media(client, temp_dir, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", temp_dir)
    from config import reload_settings

    reload_settings()
    show = os.path.join(temp_dir, "Show", "Season 01")
    os.makedirs(show)
    with open(os.path.join(show, "Show - S01E01.mkv"), "wb") as fh:
        fh.write(b"video")
    return show


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _later() -> datetime:
    return datetime.now(UTC) + timedelta(days=30)


def _record(app, action: str, **kwargs) -> int:
    from services.action_log import record_action

    with app.app_context():
        row_id = record_action(action, trigger="manual", **kwargs)
    assert row_id is not None
    return row_id


def _row(app, row_id: int):
    from db.models.activity import ActivityLog
    from extensions import db

    with app.app_context():
        db.session.expire_all()
        return db.session.get(ActivityLog, row_id)


def _undone_rows(app) -> list:
    from db.models.activity import ActivityLog
    from extensions import db

    with app.app_context():
        return db.session.query(ActivityLog).filter(ActivityLog.action == "undone").all()


def _hi_removed(client, media) -> tuple[int, str, str]:
    """Run a real 'HI removed' on a sidecar: back it up, change it, record it."""
    from services.subtitle_restore import create_or_get_bak

    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _ORIGINAL)
    bak = create_or_get_bak(sidecar)
    _write(sidecar, _CHANGED)
    row_id = _record(
        client.application,
        "hi_removed",
        file_path=sidecar,
        language="de",
        undo_kind="sub_bak",
        undo_ref=bak,
        undo_expires_at=_later(),
    )
    return row_id, sidecar, bak


def _undo(client, row_id: int):
    return client.post(f"/api/v1/activity/{row_id}/undo")


# ── sub_bak ──────────────────────────────────────────────────────────────────


def test_sub_bak_undo_restores_the_earlier_content(client, media):
    row_id, sidecar, _bak = _hi_removed(client, media)

    resp = _undo(client, row_id)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["status"] == "undone"
    assert body["entry"]["id"] == row_id
    assert body["entry"]["undo"]["undone_at"] is not None
    assert body["entry"]["undo"]["available"] is False
    assert _read(sidecar) == _ORIGINAL
    assert _row(client.application, row_id).undone_at is not None
    undone = _undone_rows(client.application)
    assert len(undone) == 1
    assert json.loads(undone[0].params_json)["action_id"] == row_id
    assert undone[0].file_path == sidecar
    assert body["undone_entry_id"] == undone[0].id


def test_second_undo_says_already_undone_and_changes_nothing(client, media):
    row_id, sidecar, _bak = _hi_removed(client, media)
    assert _undo(client, row_id).status_code == 200

    again = _undo(client, row_id)

    assert again.status_code == 409
    assert again.get_json()["code"] == "already_undone"
    assert again.get_json()["error"]
    assert _read(sidecar) == _ORIGINAL, "a second call must not swap the files back"
    assert len(_undone_rows(client.application)) == 1


def test_sub_bak_refuses_when_the_file_was_changed_since(client, media):
    row_id, sidecar, bak = _hi_removed(client, media)
    _write(sidecar, _NEWER)

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _read(sidecar) == _NEWER, "newer work is never overwritten"
    assert _read(bak) == _ORIGINAL
    assert _row(client.application, row_id).undone_at is None
    assert _undone_rows(client.application) == []


def test_without_a_fingerprint_a_newer_mtime_counts_as_changed(client, media):
    """Rows written without the target's fingerprint fall back to its mtime."""
    from db.models.activity import ActivityLog
    from extensions import db

    row_id, sidecar, _bak = _hi_removed(client, media)
    with client.application.app_context():
        row = db.session.get(ActivityLog, row_id)
        row.details_json = None
        db.session.commit()
    future = (datetime.now(UTC) + timedelta(minutes=5)).timestamp()
    os.utime(sidecar, (future, future))

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _read(sidecar) == _CHANGED


def test_without_a_fingerprint_a_later_action_on_the_file_counts_as_changed(client, media):
    from db.models.activity import ActivityLog
    from extensions import db

    row_id, sidecar, _bak = _hi_removed(client, media)
    with client.application.app_context():
        db.session.get(ActivityLog, row_id).details_json = None
        db.session.commit()
    _record(client.application, "common_fixes_applied", file_path=sidecar)

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"


def test_sub_bak_refuses_when_the_backup_is_gone(client, media):
    row_id, sidecar, bak = _hi_removed(client, media)
    os.remove(bak)

    resp = _undo(client, row_id)

    assert resp.status_code == 410
    assert resp.get_json()["code"] == "backup_missing"
    assert _read(sidecar) == _CHANGED


def test_sub_bak_refuses_a_backup_outside_the_media_folders(client, media, tmp_path):
    outside = tmp_path / "elsewhere" / ".sublarr" / "backups"
    outside.mkdir(parents=True)
    bak = outside / "Show - S01E01.de.bak.srt"
    bak.write_text(_ORIGINAL)
    row_id = _record(
        client.application,
        "hi_removed",
        file_path=str(tmp_path / "elsewhere" / "Show - S01E01.de.srt"),
        undo_kind="sub_bak",
        undo_ref=str(bak),
        undo_expires_at=_later(),
    )

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "invalid_ref"
    assert bak.read_text() == _ORIGINAL


def test_a_failed_restore_leaves_everything_unchanged(client, media, monkeypatch):
    from services import subtitle_restore

    row_id, sidecar, bak = _hi_removed(client, media)

    def _boom(_path):
        raise subtitle_restore.RestoreError("Could not restore backup: disk full")

    monkeypatch.setattr(subtitle_restore, "restore_from_bak", _boom)

    resp = _undo(client, row_id)

    assert resp.status_code == 500
    body = resp.get_json()
    assert body["code"] == "restore_failed"
    assert body["error"]
    assert _read(sidecar) == _CHANGED
    assert _read(bak) == _ORIGINAL
    assert _row(client.application, row_id).undone_at is None
    assert _undone_rows(client.application) == []


# ── refusals that need no file ───────────────────────────────────────────────


def test_unknown_row_is_404(client):
    resp = _undo(client, 999999)
    assert resp.status_code == 404
    assert resp.get_json()["code"] == "not_found"


def test_row_without_undo_kind_is_not_undoable(client):
    row_id = _record(client.application, "searched")
    resp = _undo(client, row_id)
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "not_undoable"


def test_expired_row_is_refused(client, media):
    row_id, sidecar, _bak = _hi_removed(client, media)
    from db.models.activity import ActivityLog
    from extensions import db

    with client.application.app_context():
        db.session.get(ActivityLog, row_id).undo_expires_at = datetime.now(UTC) - timedelta(hours=1)
        db.session.commit()

    resp = _undo(client, row_id)

    assert resp.status_code == 410
    assert resp.get_json()["code"] == "expired"
    assert _read(sidecar) == _CHANGED


def test_undo_of_an_undone_row_itself_is_not_offered(client, media):
    row_id, _sidecar, _bak = _hi_removed(client, media)
    body = _undo(client, row_id).get_json()
    resp = _undo(client, body["undone_entry_id"])
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "not_undoable"


def test_preflight_reports_availability_without_changing_anything(client, media):
    row_id, sidecar, _bak = _hi_removed(client, media)

    ok = client.get(f"/api/v1/activity/{row_id}/undo")
    assert ok.status_code == 200
    assert ok.get_json()["available"] is True
    assert ok.get_json()["background"] is False

    _write(sidecar, _NEWER)
    refused = client.get(f"/api/v1/activity/{row_id}/undo").get_json()
    assert refused["available"] is False
    assert refused["code"] == "changed_since"
    assert _read(sidecar) == _NEWER


# ── db ───────────────────────────────────────────────────────────────────────


def _wanted_item(app, status: str) -> int:
    from db.models.core import WantedItem
    from extensions import db

    now = datetime.now(UTC)
    with app.app_context():
        item = WantedItem(
            item_type="episode",
            title="Show — S01E01",
            file_path="/m/Show/e1.mkv",
            status=status,
            added_at=now,
            updated_at=now,
        )
        db.session.add(item)
        db.session.commit()
        return item.id


def _wanted_status(app, item_id: int) -> str:
    from db.models.core import WantedItem
    from extensions import db

    with app.app_context():
        db.session.expire_all()
        return db.session.get(WantedItem, item_id).status


def _db_row(app, item_id: int, **extra) -> int:
    ref = {"table": "wanted_items", "id": item_id, "column": "status", "old": "wanted", **extra}
    return _record(
        app,
        "requeued",
        undo_kind="db",
        undo_ref=json.dumps(ref),
        undo_expires_at=_later(),
    )


def test_db_undo_writes_the_old_value_back(client):
    item_id = _wanted_item(client.application, "ignored")
    row_id = _db_row(client.application, item_id, new="ignored")

    resp = _undo(client, row_id)

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _wanted_status(client.application, item_id) == "wanted"


def test_db_undo_refuses_when_the_value_changed_since(client):
    item_id = _wanted_item(client.application, "found")
    row_id = _db_row(client.application, item_id, new="ignored")

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _wanted_status(client.application, item_id) == "found"


def test_db_undo_refuses_columns_outside_the_allowlist(client):
    item_id = _wanted_item(client.application, "ignored")
    ref = {"table": "wanted_items", "id": item_id, "column": "file_path", "old": "/etc/passwd"}
    row_id = _record(
        client.application,
        "requeued",
        undo_kind="db",
        undo_ref=json.dumps(ref),
        undo_expires_at=_later(),
    )

    resp = _undo(client, row_id)

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "invalid_ref"


def test_db_undo_refuses_a_row_that_is_gone(client):
    row_id = _db_row(client.application, 424242)
    resp = _undo(client, row_id)
    assert resp.status_code == 410
    assert resp.get_json()["code"] == "target_missing"


@pytest.mark.parametrize("changed", ["target", "backup"])
def test_sub_bak_checks_both_files_even_if_stat_is_unchanged(client, media, changed):
    from pathlib import Path

    row_id, sidecar, bak = _hi_removed(client, media)
    path = Path(sidecar if changed == "target" else bak)
    st = path.stat()
    path.write_bytes(b"x" * st.st_size)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    before = _read(sidecar), _read(bak)
    resp = _undo(client, row_id)
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert (_read(sidecar), _read(bak)) == before
