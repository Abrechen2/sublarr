"""Tests for the History rollback feature.

Covers:
- services.subtitle_restore.backup_before_replace (single-slot semantics)
- save_subtitle preserving an existing sidecar into the bak slot
- POST /api/v1/history/<id>/rollback (same-format swap, cross-format
  upgrade rollback, missing entry/backup)
- get_download_history enrichment with previous_score/previous_format
"""

import os
from unittest.mock import MagicMock, patch

from subtitle_filename import bak_path_for

# ── backup_before_replace ─────────────────────────────────────────────────────


class TestBackupBeforeReplace:
    def test_creates_bak_when_slot_free(self, tmp_path):
        from services.subtitle_restore import backup_before_replace

        active = tmp_path / "ep.de.srt"
        active.write_text("old content", encoding="utf-8")

        bak = backup_before_replace(str(active))

        assert bak == bak_path_for(str(active))
        assert open(bak, encoding="utf-8").read() == "old content"
        # Active file itself is untouched (copy, not move).
        assert active.read_text(encoding="utf-8") == "old content"

    def test_never_overwrites_existing_bak(self, tmp_path):
        """The bak is a single-slot undo — an existing one must survive."""
        from services.subtitle_restore import backup_before_replace

        active = tmp_path / "ep.de.srt"
        active.write_text("second version", encoding="utf-8")
        existing_bak = bak_path_for(str(active))
        os.makedirs(os.path.dirname(existing_bak), exist_ok=True)
        with open(existing_bak, "w", encoding="utf-8") as f:
            f.write("pristine original")

        assert backup_before_replace(str(active)) is None
        assert open(existing_bak, encoding="utf-8").read() == "pristine original"

    def test_noop_when_active_missing(self, tmp_path):
        from services.subtitle_restore import backup_before_replace

        assert backup_before_replace(str(tmp_path / "missing.de.srt")) is None


# ── save_subtitle writes a bak before replacing ──────────────────────────────


def _make_result(content: bytes = b"1\n00:00:01,000 --> 00:00:02,000\nNeu\n"):
    from providers.base import SubtitleFormat, SubtitleResult

    r = SubtitleResult.__new__(SubtitleResult)
    r.content = content
    r.format = SubtitleFormat.SRT
    r.provider_name = "test_provider"
    r.language = "de"
    r.score = 100
    r.subtitle_id = "sub123"
    return r


def _make_manager():
    from providers import ProviderManager

    mgr = ProviderManager.__new__(ProviderManager)
    mgr._providers = {}
    return mgr


class TestSaveSubtitleBackupOnReplace:
    def test_existing_sidecar_is_preserved_into_bak(self, tmp_path):
        mgr = _make_manager()
        result = _make_result()
        output = str(tmp_path / "episode.de.srt")
        with open(output, "w", encoding="utf-8") as f:
            f.write("previous version")

        mock_settings = MagicMock(media_path=str(tmp_path), dedup_on_download=False)
        with (
            patch("config.get_settings", return_value=mock_settings),
            patch("security_utils.is_safe_path", return_value=True),
        ):
            saved = mgr.save_subtitle(result, output)

        assert os.path.isfile(saved)
        bak = bak_path_for(output)
        assert os.path.isfile(bak), "replaced sidecar must be preserved in the bak slot"
        assert open(bak, encoding="utf-8").read() == "previous version"

    def test_fresh_save_creates_no_bak(self, tmp_path):
        mgr = _make_manager()
        result = _make_result()
        output = str(tmp_path / "episode.de.srt")

        mock_settings = MagicMock(media_path=str(tmp_path), dedup_on_download=False)
        with (
            patch("config.get_settings", return_value=mock_settings),
            patch("security_utils.is_safe_path", return_value=True),
        ):
            mgr.save_subtitle(result, output)

        assert not os.path.exists(bak_path_for(output))


# ── Rollback route ───────────────────────────────────────────────────────────


def _record_download(client, file_path, fmt="srt", lang="de", score=100, upgraded_from_id=None):
    from db.providers import record_subtitle_download

    with client.application.app_context():
        record_subtitle_download(
            "test_provider",
            "sub123",
            lang,
            fmt,
            file_path,
            score,
            upgraded_from_id=upgraded_from_id,
        )
        from db.providers import get_latest_download_id

        return get_latest_download_id(file_path)


class TestRollbackRoute:
    def test_entry_not_found(self, client):
        resp = client.post("/api/v1/history/999999/rollback")
        assert resp.status_code == 404

    def test_no_backup_returns_404(self, client, tmp_path):
        mkv = tmp_path / "ep.mkv"
        mkv.touch()
        sidecar = tmp_path / "ep.de.srt"
        sidecar.write_text("current", encoding="utf-8")
        dl_id = _record_download(client, str(mkv))

        resp = client.post(f"/api/v1/history/{dl_id}/rollback")
        assert resp.status_code == 404
        assert "backup" in resp.get_json()["error"].lower()

    def test_same_format_rollback_swaps_active_and_bak(self, client, tmp_path):
        mkv = tmp_path / "ep.mkv"
        mkv.touch()
        sidecar = tmp_path / "ep.de.srt"
        sidecar.write_text("new version", encoding="utf-8")
        bak = bak_path_for(str(sidecar))
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        with open(bak, "w", encoding="utf-8") as f:
            f.write("old version")
        dl_id = _record_download(client, str(mkv))

        resp = client.post(f"/api/v1/history/{dl_id}/rollback")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["status"] == "restored"
        assert sidecar.read_text(encoding="utf-8") == "old version"
        # Swap semantics: invoking rollback again flips back.
        assert open(bak, encoding="utf-8").read() == "new version"

    def test_cross_format_rollback_restores_old_and_retires_new(self, client, tmp_path):
        mkv = tmp_path / "ep.mkv"
        mkv.touch()
        # The upgrade replaced ep.de.srt with ep.de.ass; the old SRT was
        # preserved in its bak slot at upgrade time.
        old_srt_active = tmp_path / "ep.de.srt"
        old_bak = bak_path_for(str(old_srt_active))
        os.makedirs(os.path.dirname(old_bak), exist_ok=True)
        with open(old_bak, "w", encoding="utf-8") as f:
            f.write("old srt version")
        new_ass = tmp_path / "ep.de.ass"
        new_ass.write_text("new ass version", encoding="utf-8")

        prev_id = _record_download(client, str(mkv), fmt="srt", score=100)
        new_id = _record_download(client, str(mkv), fmt="ass", score=180, upgraded_from_id=prev_id)

        resp = client.post(f"/api/v1/history/{new_id}/rollback")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["status"] == "restored"
        assert old_srt_active.read_text(encoding="utf-8") == "old srt version"
        assert not new_ass.exists(), "the upgraded ASS must be retired"
        # The retired ASS is itself recoverable from its bak slot.
        assert open(bak_path_for(str(new_ass)), encoding="utf-8").read() == "new ass version"


# ── History listing enrichment ───────────────────────────────────────────────


class TestHistoryPreviousFields:
    def test_upgrade_entry_carries_previous_score_and_format(self, client, tmp_path):
        mkv = tmp_path / "ep.mkv"
        mkv.touch()
        prev_id = _record_download(client, str(mkv), fmt="srt", score=90)
        _record_download(client, str(mkv), fmt="ass", score=150, upgraded_from_id=prev_id)

        resp = client.get("/api/v1/history")
        assert resp.status_code == 200
        entries = resp.get_json()["data"]
        by_format = {e["format"]: e for e in entries}
        assert by_format["ass"]["upgraded_from_id"] == prev_id
        assert by_format["ass"]["previous_score"] == 90
        assert by_format["ass"]["previous_format"] == "srt"
        assert by_format["srt"]["previous_score"] is None


def test_format_rollback_refuses_an_occupied_target_and_keeps_both(client, tmp_path):
    from pathlib import Path

    video = tmp_path / "show.mkv"
    video.touch()
    srt, ass = tmp_path / "show.de.srt", tmp_path / "show.de.ass"
    backup = Path(bak_path_for(str(srt)))
    backup.parent.mkdir(parents=True)
    backup.write_text("original")
    srt.write_text("new download")
    ass.write_text("upgraded")
    prev = _record_download(client, str(video))
    current = _record_download(client, str(video), fmt="ass", upgraded_from_id=prev)
    resp = client.post(f"/api/v1/history/{current}/rollback")
    assert resp.status_code == 409
    assert srt.read_text() == "new download"
    assert ass.read_text() == "upgraded" and backup.read_text() == "original"


def test_replacement_is_aborted_if_the_backup_fails(tmp_path):
    import pytest

    output = tmp_path / "episode.de.srt"
    output.write_bytes(b"only copy")
    with (
        patch(
            "config.get_settings",
            return_value=MagicMock(media_path=str(tmp_path), dedup_on_download=False),
        ),
        patch("utils.atomic_write.atomic_copyfile", side_effect=OSError("disk full")),
        pytest.raises(RuntimeError, match="disk full"),
    ):
        _make_manager().save_subtitle(_make_result(), str(output))
    assert output.read_bytes() == b"only copy"


def test_restore_never_overwrites_a_previous_interrupted_swap(tmp_path):
    from pathlib import Path

    from services.subtitle_restore import create_or_get_bak, restore_from_bak

    active = tmp_path / "show.de.srt"
    active.write_text("before")
    backup = create_or_get_bak(str(active))
    previous = Path(backup + ".swap-tmp")
    previous.write_text("interrupted")
    active.write_text("after")
    restore_from_bak(str(active))
    assert previous.read_text() == "interrupted"
    assert active.read_text() == "before" and Path(backup).read_text() == "after"


def test_backup_slot_claimed_during_copy_is_never_overwritten(tmp_path):
    import shutil
    from pathlib import Path

    import pytest

    from services.subtitle_restore import create_or_get_bak

    active = tmp_path / "show.de.srt"
    active.write_bytes(b"current")
    backup = Path(bak_path_for(str(active)))
    copy = shutil.copyfileobj

    def fill_slot(reader, writer):
        copy(reader, writer)
        backup.write_bytes(b"from another process")

    with (
        patch("utils.atomic_write.shutil.copyfileobj", side_effect=fill_slot),
        pytest.raises(FileExistsError),
    ):
        create_or_get_bak(str(active))
    assert backup.read_bytes() == b"from another process"
    assert active.read_bytes() == b"current"


def test_format_rollback_refuses_an_alias_at_the_old_format_path(client, tmp_path):
    from pathlib import Path

    video = tmp_path / "Film.mkv"
    video.touch()
    backup = Path(bak_path_for(str(tmp_path / "Film.de.srt")))
    backup.parent.mkdir(parents=True)
    backup.write_text("before")
    other = tmp_path / "Film.GER.SRT"
    other.write_text("user")
    ass = tmp_path / "Film.de.ass"
    ass.write_text("upgraded")
    prev = _record_download(client, str(video))
    current = _record_download(client, str(video), fmt="ass", upgraded_from_id=prev)
    assert client.post(f"/api/v1/history/{current}/rollback").status_code == 409
    assert not (tmp_path / "Film.de.srt").exists()
    assert ass.read_text() == "upgraded" and other.read_text() == "user"
    assert backup.read_text() == "before"


def test_changed_backup_during_swap_preserves_active(tmp_path, monkeypatch):
    from pathlib import Path

    import pytest

    from services.subtitle_restore import RestoreError, create_or_get_bak, restore_from_bak
    from utils import atomic_write

    active = tmp_path / "show.de.srt"
    active.write_text("before")
    backup = Path(create_or_get_bak(str(active)))
    active.write_text("now")
    move = atomic_write.move_no_replace

    def change_after_parking(src, dst):
        move(src, dst)
        if src == str(active):
            backup.write_text("edited")

    monkeypatch.setattr(atomic_write, "move_no_replace", change_after_parking)
    with pytest.raises(RestoreError):
        restore_from_bak(str(active))
    assert active.read_text() == "now" and backup.read_text() == "edited"


def test_format_rollback_refuses_backup_edited_during_retirement(client, tmp_path, monkeypatch):
    from pathlib import Path

    from services import subtitle_restore

    video = tmp_path / "Film.mkv"
    video.touch()
    backup = Path(bak_path_for(str(tmp_path / "Film.de.srt")))
    backup.parent.mkdir(parents=True)
    backup.write_text("before")
    ass = tmp_path / "Film.de.ass"
    ass.write_text("upgraded")
    prev = _record_download(client, str(video))
    current = _record_download(client, str(video), fmt="ass", upgraded_from_id=prev)
    preserve = subtitle_restore.backup_before_replace

    def change_while_staging(path):
        result = preserve(path)
        backup.write_text("edited")
        return result

    monkeypatch.setattr(subtitle_restore, "backup_before_replace", change_while_staging)
    assert client.post(f"/api/v1/history/{current}/rollback").status_code == 409
    assert ass.read_text() == "upgraded" and backup.read_text() == "edited"
    assert not (tmp_path / "Film.de.srt").exists()
