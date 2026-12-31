"""Undo of trash batches, container backups and health fixes, on real files."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

_OLD = "1\n00:00:01,000 --> 00:00:02,000\nAlt\n"
_NEW = "1\n00:00:01,000 --> 00:00:02,000\nNeu\n"


@pytest.fixture
def media(client, temp_dir, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", temp_dir)
    from config import reload_settings

    reload_settings()
    show = os.path.join(temp_dir, "Show", "Season 01")
    os.makedirs(show)
    return show


@pytest.fixture
def background(monkeypatch):
    """Capture background work instead of running it on the pool."""
    queued: list = []
    import services.action_undo as action_undo

    monkeypatch.setattr(action_undo, "submit_background", lambda fn, *a, **k: queued.append(fn))
    return queued


def _write(path: str, data) -> None:
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode) as fh:
        fh.write(data)


def _read(path: str):
    with open(path, "rb") as fh:
        return fh.read()


def _record(app, action: str, **kwargs) -> int:
    from services.action_log import record_action

    with app.app_context():
        row_id = record_action(
            action,
            trigger="manual",
            undo_expires_at=datetime.now(UTC) + timedelta(days=7),
            **kwargs,
        )
    assert row_id is not None
    return row_id


def _undone_at(app, row_id: int):
    from db.models.activity import ActivityLog
    from extensions import db

    with app.app_context():
        db.session.expire_all()
        return db.session.get(ActivityLog, row_id).undone_at


# ── trash_batch ──────────────────────────────────────────────────────────────


def _trash(client, media) -> tuple[int, str, str]:
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _OLD)
    batch_id = client.delete("/api/v1/library/subtitles", json={"paths": [sidecar]}).get_json()[
        "batch_id"
    ]
    assert not os.path.exists(sidecar)
    row_id = _record(
        client.application,
        "trashed",
        file_path=sidecar,
        undo_kind="trash_batch",
        undo_ref=batch_id,
    )
    return row_id, sidecar, batch_id


def test_trash_undo_puts_the_file_back(client, media):
    row_id, sidecar, batch_id = _trash(client, media)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _read(sidecar).decode() == _OLD
    assert _undone_at(client.application, row_id) is not None
    batches = client.get("/api/v1/library/trash").get_json()["batches"]
    assert batch_id not in [b["batch_id"] for b in batches]


def test_trash_undo_refuses_when_a_file_was_saved_there_since(client, media):
    row_id, sidecar, batch_id = _trash(client, media)
    _write(sidecar, _NEW)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "target_occupied"
    assert _read(sidecar).decode() == _NEW
    batches = client.get("/api/v1/library/trash").get_json()["batches"]
    assert batch_id in [b["batch_id"] for b in batches], "the trashed file stays restorable"
    assert _undone_at(client.application, row_id) is None


def test_trash_undo_restores_all_files_of_the_batch_or_none(client, media):
    first = os.path.join(media, "Show - S01E01.de.srt")
    second = os.path.join(media, "Show - S01E02.de.srt")
    _write(first, _OLD)
    _write(second, _OLD)
    batch_id = client.delete(
        "/api/v1/library/subtitles", json={"paths": [first, second]}
    ).get_json()["batch_id"]
    row_id = _record(
        client.application, "trashed", file_path=first, undo_kind="trash_batch", undo_ref=batch_id
    )
    _write(second, _NEW)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert not os.path.exists(first), "nothing is restored when one file cannot be"
    assert _read(second).decode() == _NEW


def test_trash_undo_refuses_an_emptied_batch(client, media):
    row_id, _sidecar, batch_id = _trash(client, media)
    assert client.delete(f"/api/v1/library/trash/{batch_id}").status_code == 200

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 410
    assert resp.get_json()["code"] == "backup_missing"


def test_trash_undo_refuses_a_malformed_batch_id(client, media):
    row_id = _record(client.application, "trashed", undo_kind="trash_batch", undo_ref="../../etc")
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "invalid_ref"


# ── remux_bak ────────────────────────────────────────────────────────────────


def _stripped(client, media) -> tuple[int, str, str]:
    """A real container backup as remux leaves it: original in the trash + origin record."""
    from remux.backup_cleanup import record_replacement, write_origin

    video = os.path.join(media, "Show - S01E01.mkv")
    trash = os.path.join(os.environ["SUBLARR_MEDIA_PATH"], ".sublarr", "trash", "2026-12-11")
    os.makedirs(trash)
    bak = os.path.join(trash, "Show - S01E01.mkv.1765400000.bak")
    _write(bak, b"original container with the english track")
    write_origin(bak, video)
    _write(video, b"remuxed container")
    record_replacement(bak, video)
    row_id = _record(
        client.application,
        "audio_cleaned",
        file_path=video,
        undo_kind="remux_bak",
        undo_ref=bak,
    )
    return row_id, video, bak


def test_remux_undo_runs_in_the_background_and_restores_the_video(client, media, background):
    row_id, video, bak = _stripped(client, media)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 202, resp.get_data(as_text=True)
    handle = resp.get_json()["handle"]
    assert resp.get_json()["estimate_minutes"] >= 1
    assert _read(video) == b"remuxed container", "nothing happens inside the request"
    running = client.get("/api/v1/system/running").get_json()["tasks"]
    assert "action_undo" in [t["id"] for t in running]
    state = client.get(f"/api/v1/activity/undo/jobs/{handle}").get_json()
    assert state["status"] == "running"

    background.pop()()

    assert _read(video) == b"original container with the english track"
    assert not os.path.exists(bak)
    assert not os.path.exists(bak + ".origin.json")
    assert _undone_at(client.application, row_id) is not None
    state = client.get(f"/api/v1/activity/undo/jobs/{handle}").get_json()
    assert state["status"] == "done"
    assert state["entry"]["undo"]["undone_at"] is not None
    running = client.get("/api/v1/system/running").get_json()["tasks"]
    assert "action_undo" not in [t["id"] for t in running]


def test_a_double_click_while_the_restore_runs_is_refused(client, media, background):
    row_id, video, _bak = _stripped(client, media)
    assert client.post(f"/api/v1/activity/{row_id}/undo").status_code == 202

    again = client.post(f"/api/v1/activity/{row_id}/undo")

    assert again.status_code == 409
    assert again.get_json()["code"] == "undo_in_progress"
    assert len(background) == 1
    background.pop()()
    assert client.post(f"/api/v1/activity/{row_id}/undo").get_json()["code"] == "already_undone"


def test_remux_undo_refuses_when_the_video_was_replaced_since(client, media, background):
    row_id, video, bak = _stripped(client, media)
    _write(video, b"sonarr upgrade, a different release")

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert background == []
    assert _read(video) == b"sonarr upgrade, a different release"
    assert os.path.exists(bak)


def test_remux_undo_rechecks_before_it_replaces(client, media, background):
    """The video can change between the request and the background run."""
    row_id, video, bak = _stripped(client, media)
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    handle = resp.get_json()["handle"]
    _write(video, b"sonarr upgrade landed meanwhile")

    background.pop()()

    assert _read(video) == b"sonarr upgrade landed meanwhile"
    assert os.path.exists(bak)
    assert _undone_at(client.application, row_id) is None
    state = client.get(f"/api/v1/activity/undo/jobs/{handle}").get_json()
    assert state["status"] == "failed"
    assert state["code"] == "changed_since"
    # A failed run releases the row: once the cause is gone it can run again.
    assert client.post(f"/api/v1/activity/{row_id}/undo").status_code == 409


def test_remux_undo_refuses_a_missing_backup(client, media, background):
    row_id, _video, bak = _stripped(client, media)
    os.remove(bak)
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    assert resp.status_code == 410
    assert resp.get_json()["code"] == "backup_missing"


def test_remux_undo_refuses_a_backup_of_another_video(client, media, background):
    from remux.backup_cleanup import write_origin

    row_id, _video, bak = _stripped(client, media)
    write_origin(bak, os.path.join(media, "Other - S01E01.mkv"))
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "invalid_ref"


def test_remux_preflight_estimates_the_duration(client, media):
    row_id, _video, _bak = _stripped(client, media)
    body = client.get(f"/api/v1/activity/{row_id}/undo").get_json()
    assert body["available"] is True
    assert body["background"] is True
    assert body["estimate_minutes"] >= 1


# ── health_fix ───────────────────────────────────────────────────────────────


def _shifted(client, media) -> tuple[int, str, str]:
    """A real shift_timing fix: original moved to the trash, target rewritten."""
    from services.subtitle_health import store
    from services.subtitle_health.fixers.common import backup_sidecar
    from services.subtitle_health.raw_io import md5_bytes

    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _OLD.encode())
    trashed = backup_sidecar(sidecar)
    assert trashed
    _write(sidecar, _NEW.encode())
    with client.application.app_context():
        fix_id = store.record_fix(
            finding_id=None,
            fixer="shift_timing",
            action="shift_timing",
            target_path=sidecar,
            trashed_original_path=trashed,
            original_hash=md5_bytes(_OLD.encode()),
            fixed_hash=md5_bytes(_NEW.encode()),
            reversible=True,
        )
    row_id = _record(
        client.application,
        "health_fixed",
        file_path=sidecar,
        undo_kind="health_fix",
        undo_ref=str(fix_id),
    )
    return row_id, sidecar, trashed


def test_health_fix_undo_restores_the_original(client, media):
    row_id, sidecar, trashed = _shifted(client, media)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _read(sidecar).decode() == _OLD
    assert not os.path.exists(trashed)


def test_health_fix_undo_refuses_when_the_fixed_file_changed(client, media):
    row_id, sidecar, trashed = _shifted(client, media)
    _write(sidecar, b"edited by hand afterwards")

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _read(sidecar) == b"edited by hand afterwards"
    assert os.path.exists(trashed)


def test_health_fix_undo_refuses_when_a_removed_file_came_back(client, media):
    """A fix that took the file away must not overwrite one saved there since."""
    from services.subtitle_health import store
    from services.subtitle_health.fixers.common import backup_sidecar

    sidecar = os.path.join(media, "Show - S01E01.en.srt")
    _write(sidecar, _OLD.encode())
    trashed = backup_sidecar(sidecar)
    with client.application.app_context():
        fix_id = store.record_fix(
            finding_id=None,
            fixer="trash_sidecar",
            action="trash_sidecar",
            target_path=sidecar,
            trashed_original_path=trashed,
            original_hash="",
            fixed_hash="",
            reversible=True,
        )
    row_id = _record(
        client.application,
        "health_fixed",
        file_path=sidecar,
        undo_kind="health_fix",
        undo_ref=str(fix_id),
    )
    _write(sidecar, _NEW.encode())

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "target_occupied"
    assert _read(sidecar).decode() == _NEW


def test_health_fix_undo_refuses_a_fix_that_is_not_reversible(client, media):
    from services.subtitle_health import store

    with client.application.app_context():
        fix_id = store.record_fix(
            finding_id=None,
            fixer="extract_clean_sidecar",
            action="extract_clean_sidecar",
            target_path=os.path.join(media, "x.de.srt"),
            trashed_original_path=None,
            original_hash="",
            fixed_hash="",
            reversible=False,
        )
    row_id = _record(
        client.application, "health_fixed", undo_kind="health_fix", undo_ref=str(fix_id)
    )
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "not_undoable"


def test_a_backup_on_another_drive_is_copied_back(tmp_path, monkeypatch):
    """os.replace cannot cross filesystems; the restore copies and swaps instead."""
    import errno

    from remux import backup_cleanup

    bak = tmp_path / "trash" / "v.mkv.1.bak"
    bak.parent.mkdir()
    bak.write_bytes(b"original")
    backup_cleanup.write_origin(str(bak), str(tmp_path / "v.mkv"))
    video = tmp_path / "v.mkv"
    video.write_bytes(b"remuxed")
    backup_cleanup.record_replacement(str(bak), str(video))
    real_replace = os.replace

    def cross_device(src, dst):
        if src == str(bak):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", cross_device)

    backup_cleanup.restore_backup_file(str(bak), str(video))

    assert video.read_bytes() == b"original"
    assert not bak.exists()
    assert not os.path.exists(str(bak) + ".origin.json")


def test_remux_undo_refuses_a_same_size_replacement_with_preserved_mtime(client, media, background):
    row_id, video, bak = _stripped(client, media)
    st = os.stat(video)
    _write(video, b"x" * st.st_size)
    os.utime(video, ns=(st.st_atime_ns, st.st_mtime_ns))
    resp = client.post(f"/api/v1/activity/{row_id}/undo")
    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _read(video) == b"x" * st.st_size and os.path.exists(bak)


def test_legacy_rename_is_refused_at_preflight(client, media):
    from services.subtitle_health import store

    orig = os.path.join(media, "a.en.srt")
    renamed = os.path.join(media, "a.de.srt")
    _write(renamed, _NEW)
    with client.application.app_context():
        fix_id = store.record_fix(
            finding_id=None,
            fixer="metadata_correction",
            action="metadata_correction",
            target_path=orig,
            trashed_original_path=renamed,
            original_hash="",
            fixed_hash="",
            reversible=True,
        )
    row_id = _record(
        client.application,
        "health_fixed",
        file_path=orig,
        undo_kind="health_fix",
        undo_ref=str(fix_id),
    )
    endpoint = f"/api/v1/activity/{row_id}/undo"
    assert client.get(endpoint).get_json()["code"] == "changed_since"
    assert client.post(endpoint).status_code == 409
    assert _read(renamed).decode() == _NEW


def test_health_video_hashes_only_in_the_worker(client, media, background, monkeypatch):
    from services.subtitle_health import store
    from services.subtitle_health.fixers import rollback
    from utils.file_revision import file_sha256

    _, video, bak = _stripped(client, media)
    with client.application.app_context():
        fix_id = store.record_fix(
            finding_id=None,
            fixer="remux_track",
            action="remux_track",
            target_path=video,
            trashed_original_path=bak,
            original_hash=file_sha256(bak),
            fixed_hash=file_sha256(video),
            reversible=True,
        )
    row_id = _record(
        client.application,
        "health_fixed",
        file_path=video,
        undo_kind="health_fix",
        undo_ref=str(fix_id),
    )
    reads = []

    def tracked(path):
        reads.append(path)
        return file_sha256(path)

    monkeypatch.setattr(rollback, "file_sha256", tracked)
    endpoint = f"/api/v1/activity/{row_id}/undo"
    assert client.get(endpoint).get_json()["available"]
    assert client.post(endpoint).status_code == 202
    background.pop()()
    assert set(reads) == {video, bak}
    assert len(reads) == 2
    assert _read(video) == b"original container with the english track"
    assert not os.path.exists(bak + ".origin.json")
