import os
import shutil

from services.subtitle_health import store
from services.subtitle_health.fixers import quarantine_sidecar, rollback, trash_sidecar
from services.subtitle_health.raw_io import md5_bytes


def test_quarantine_moves_file(tmp_path, app_ctx):
    p = tmp_path / "x.de.srt"
    p.write_bytes(b"english content tagged de")
    res = quarantine_sidecar.apply(str(p))
    assert res["changed"] is True
    assert not p.exists()  # moved to quarantine
    assert os.path.exists(res["quarantined_path"])


def test_trash_sidecar_records_manifest(tmp_path, app_ctx, monkeypatch):
    p = tmp_path / "x.de.srt"
    p.write_bytes(b"bogus de content")
    monkeypatch.setattr(
        "services.subtitle_health.fixers.trash_sidecar.backup_sidecar",
        lambda path, digest: str(tmp_path / "trash_x.de.srt"),
    )
    res = trash_sidecar.apply(str(p))
    assert res["changed"] is True
    assert res["fix_id"]


def test_rollback_restores_original(tmp_path, app_ctx):
    orig = tmp_path / "x.de.srt"
    orig.write_bytes(b"ORIGINAL")
    trashed = tmp_path / "trash" / "x.de.srt"
    trashed.parent.mkdir()
    shutil.move(str(orig), str(trashed))
    orig.write_bytes(b"FIXED")  # simulate the fixed file in place
    fix_id = store.record_fix(
        finding_id=None,
        fixer="repair_escapes",
        action="repair_escapes",
        target_path=str(orig),
        trashed_original_path=str(trashed),
        original_hash=md5_bytes(b"ORIGINAL"),
        fixed_hash=md5_bytes(b"FIXED"),
        reversible=True,
    )
    res = rollback.apply(fix_id)
    assert res["restored"] is True
    assert orig.read_bytes() == b"ORIGINAL"


def test_rollback_checks_backup_again_after_parking_the_fix(tmp_path, app_ctx, monkeypatch):
    active = tmp_path / "x.de.srt"
    backup = tmp_path / "saved.srt"
    active.write_bytes(b"FIXED")
    backup.write_bytes(b"ORIGINAL")
    fix_id = store.record_fix(
        finding_id=None,
        fixer="repair_escapes",
        action="repair_escapes",
        target_path=str(active),
        trashed_original_path=str(backup),
        original_hash=md5_bytes(b"ORIGINAL"),
        fixed_hash=md5_bytes(b"FIXED"),
        reversible=True,
    )
    move = rollback.move_no_replace

    def change_backup(src, dst):
        move(src, dst)
        if src == str(active):
            backup.write_bytes(b"EXTERNAL")

    monkeypatch.setattr(rollback, "move_no_replace", change_backup)
    assert not rollback.apply(fix_id)["restored"]
    assert active.read_bytes() == b"FIXED"
    assert backup.read_bytes() == b"EXTERNAL"


def test_legacy_remux_never_restores_unverified_backup(tmp_path, app_ctx):
    active = tmp_path / "episode.mkv"
    backup = tmp_path / "old.bak"
    backup.write_bytes(b"user file")
    fix_id = store.record_fix(
        finding_id=None,
        fixer="remux_track",
        action="remux_track",
        target_path=str(active),
        trashed_original_path=str(backup),
        original_hash="",
        fixed_hash="",
        reversible=True,
    )
    assert not rollback.apply(fix_id)["restored"]
    assert not active.exists()
    assert backup.read_bytes() == b"user file"
