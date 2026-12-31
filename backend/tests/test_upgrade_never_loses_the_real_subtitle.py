"""An upgrade may not destroy the real subtitle it was meant to improve.

Prod 1.14.5, four days of logs (2026-09-21..25):

* 783 "Upgrade approved — SRT->ASS format upgrade", 730 of them to a LOWER
  score. OpenSubtitles results carry no format until they are downloaded, the
  ASS step lets UNKNOWN through, and Step 1 then judged the download as "ass"
  by fiat — a real SRT was deleted and replaced by another (worse) SRT, again
  on every scan, because the file was still an SRT afterwards.
* ``os.remove(old_srt)`` ran before ``save_subtitle``. When the save failed
  (animetosho, "Subtitle too large: 5815 KB > 5120 KB") the episode was left
  with no subtitle at all — Danganronpa S01E01/E02 lost their ``.en.srt``.
* A rejected upgrade returned without a backoff, so the item was re-searched
  with a full provider fan-out on every tick.
* Paths that bypass the Step-1 guard (sidecar translate, the automation drain,
  standalone items whose flag is not set) still machine-translated beside a
  real target subtitle — against the owner's rule that a self-made
  translation is always the last resort.
"""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from providers.base import SubtitleFormat

_SRT = b"1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
_ASS = b"[Script Info]\nScriptType: v4.00+\n"


def _touch(path, content=_SRT):
    path.write_bytes(content)
    return str(path)


def _ctx(video, *, content=_ASS, fmt=SubtitleFormat.ASS, save=None, upgrade=True):
    result = SimpleNamespace(
        content=content,
        score=300,
        provider_name="opensubtitles",
        subtitle_id="x1",
        format=fmt,
        score_breakdown={},
        language="de",
    )
    manager = MagicMock()
    manager.search_and_download_best.return_value = result

    def _save(res, output_path, series_id=None, movie_id=None, instance_name=None):
        with open(output_path, "wb") as fh:
            fh.write(res.content)
        return output_path

    manager.save_subtitle.side_effect = save or _save
    settings = MagicMock(
        upgrade_prefer_ass=True,
        upgrade_min_score_delta=0,
        upgrade_window_days=0,
        upgrade_protect_user_modified=True,
    )
    return {
        "item": {"id": 7, "sonarr_series_id": None},
        "item_id": 7,
        "item_lang": "de",
        "settings": settings,
        "manager": manager,
        "query": MagicMock(),
        "_pf": {"must_contain": [], "must_not_contain": []},
        "file_path": str(video),
        "is_upgrade": upgrade,
        "current_score": 150,
        "dry_run": False,
    }


@pytest.fixture
def fx():
    from services.subtitle_versions import backup_before_change
    from wanted_search import process as proc

    with (
        patch.object(proc, "should_upgrade", return_value=(True, "ass beats srt")) as judge,
        patch.object(proc, "record_upgrade") as upgrade,
        patch.object(proc, "record_subtitle_download") as download,
        patch.object(proc, "delete_wanted_item"),
        patch.object(proc, "update_wanted_status"),
        patch.object(proc, "verify_dubtitle_on_keep", return_value=True),
        patch.object(proc, "_try_auto_sync"),
        patch("nfo_export.maybe_write_nfo"),
        patch(
            "services.subtitle_versions.backup_before_change", wraps=backup_before_change
        ) as backup,
        patch("db.quality.is_user_modified", return_value=False) as guard,
        patch("db.quality.clear_user_modified"),
        patch("db.providers.get_latest_download_id", return_value=42),
        patch("services.wanted_search_runner.record_search_outcome") as outcome,
    ):
        yield SimpleNamespace(
            judge=judge,
            upgrade=upgrade,
            guard=guard,
            outcome=outcome,
            backup=backup,
            download=download,
        )


class TestFormatIsCheckedAfterDownload:
    @pytest.mark.parametrize("fmt", [SubtitleFormat.SRT, SubtitleFormat.UNKNOWN])
    def test_an_srt_download_is_no_srt_to_ass_upgrade(self, tmp_path, fx, fmt):
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E06.mkv"
        _touch(tmp_path / "Show - S01E06.de.srt", b"1\n00:00:01,000 --> 00:00:02,000\nEcht\n")
        ctx = _ctx(video, content=_SRT, fmt=fmt)

        assert proc._try_target_ass_direct(ctx) is None
        assert (tmp_path / "Show - S01E06.de.srt").read_bytes().endswith(b"Echt\n")
        assert not ctx["manager"].save_subtitle.called
        assert not fx.upgrade.called

    def test_a_real_ass_still_upgrades(self, tmp_path, fx):
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E06.mkv"
        _touch(tmp_path / "Show - S01E06.de.srt")

        out = proc._try_target_ass_direct(_ctx(video, fmt=SubtitleFormat.UNKNOWN))

        assert out["status"] == "found"
        assert (tmp_path / "Show - S01E06.de.ass").exists()
        assert not (tmp_path / "Show - S01E06.de.srt").exists()


class TestOldSubtitleOutlivesAFailedSave:
    def test_a_failed_save_keeps_the_old_srt(self, tmp_path, fx):
        from wanted_search import process as proc

        def boom(*_a, **_kw):
            raise RuntimeError("Subtitle too large: 5815 KB > 5120 KB limit")

        video = tmp_path / "Danganronpa - S01E01.mkv"
        _touch(tmp_path / "Danganronpa - S01E01.de.srt")

        assert proc._try_target_ass_direct(_ctx(video, save=boom)) is None
        assert (tmp_path / "Danganronpa - S01E01.de.srt").exists(), "the real subtitle is gone"
        assert not fx.upgrade.called, "no upgrade happened, none may be recorded"


class TestRejectedUpgradeBacksOff:
    def test_score_rejection_books_a_miss(self, tmp_path, fx):
        from wanted_search import process as proc

        fx.judge.return_value = (False, "score delta too small")
        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / "Show - S01E01.de.srt")

        out = proc._try_target_ass_direct(_ctx(video))

        assert out["status"] == "skipped"
        fx.outcome.assert_called_once_with(7, kind="no_result")

    def test_user_modified_rejection_books_a_miss(self, tmp_path, fx):
        from wanted_search import process as proc

        fx.guard.return_value = True
        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / "Show - S01E01.de.srt")

        out = proc._try_target_ass_direct(_ctx(video))

        assert out["status"] == "skipped"
        fx.outcome.assert_called_once_with(7, kind="no_result")


class TestNoMachineTranslationBesideARealSubtitle:
    def _fallback_ctx(self, video):
        return {
            "item": {"id": 9, "sonarr_series_id": None},
            "item_id": 9,
            "item_lang": "de",
            "auto_translate": True,
            "file_path": str(video),
        }

    @pytest.mark.parametrize("name", ["Show - S01E01.de.srt", "Show - S01E01.ger.srt"])
    def test_translate_fallback_refuses_when_a_target_subtitle_exists(self, tmp_path, name):
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / name)
        with (
            patch("translator.translate_file") as translate,
            patch.object(proc, "update_wanted_status"),
            patch("services.wanted_search_runner.record_search_outcome") as outcome,
        ):
            out = proc._fallback_translate_file(self._fallback_ctx(video))

        assert not translate.called
        assert out["reason"] == "target_subtitle_exists"
        assert not outcome.called, "these paths have no backoff gate — booking a miss burns it"

    def test_a_real_target_subtitle_on_disk_stops_after_step_one(self, tmp_path):
        """Standalone rows carry existing_sub='srt' but no upgrade flag."""
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / "Show - S01E01.de.srt")
        ctx = {
            "item": {"id": 42, "sonarr_series_id": None},
            "item_id": 42,
            "item_lang": "de",
            "file_path": str(video),
            "settings": MagicMock(wanted_skip_srt_on_no_ass=False),
            "auto_translate": True,
            "ass_had_results": False,
            "dry_run": False,
            "allow_translate_fallback": True,
            "is_upgrade": False,
        }
        with (
            patch.object(proc, "_try_target_ass_direct", return_value=None),
            patch.object(proc, "_try_source_ass_translation") as s2,
            patch.object(proc, "_try_target_srt_direct") as s3,
            patch.object(proc, "_fallback_translate_file") as s5,
            patch.object(proc, "update_wanted_status"),
            patch("services.wanted_search_runner.record_search_outcome"),
        ):
            out = proc._run_search_steps(ctx)

        assert out["status"] == "not_found"
        assert not (s2.called or s3.called or s5.called)


def test_mt_reseek_still_searches_past_step_one(tmp_path):
    """mt_reseek's on-disk target IS the machine translation it re-seeks against."""
    from wanted_search import process as proc

    video = tmp_path / "Show - S01E01.mkv"
    _touch(tmp_path / "Show - S01E01.de.srt")
    ctx = {
        "item": {"id": 42, "sonarr_series_id": None},
        "item_id": 42,
        "item_lang": "de",
        "file_path": str(video),
        "settings": MagicMock(wanted_skip_srt_on_no_ass=False),
        "auto_translate": False,
        "ass_had_results": False,
        "dry_run": True,
        "allow_translate_fallback": True,
        "is_upgrade": False,
        "target_on_disk_is_mt": True,
    }
    with (
        patch.object(proc, "_try_target_ass_direct", return_value=None),
        patch.object(proc, "_try_target_srt_direct", return_value={"status": "found"}) as s3,
    ):
        out = proc._run_search_steps(ctx)

    assert s3.called and out["status"] == "found"


def test_sidecar_split_leaves_items_with_a_target_subtitle_to_the_search(tmp_path):
    from services.wanted_search_filters import _split_local_translate_items

    video = tmp_path / "Show - S01E01.mkv"
    _touch(tmp_path / "Show - S01E01.en.ass", _ASS)
    base = {"file_path": str(video), "target_language": "de", "existing_sub": ""}
    items = [
        {**base, "id": 1},
        {**base, "id": 2, "upgrade_candidate": True, "existing_sub": "srt"},
        {**base, "id": 3, "existing_sub": "srt"},
    ]
    local, remaining = _split_local_translate_items(items, MagicMock(wanted_auto_translate=True))

    assert [i["id"] for i in local] == [1]
    assert sorted(i["id"] for i in remaining) == [2, 3]


def test_drain_closes_a_sidecar_row_whose_target_already_exists(app_ctx):
    from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository
    from services.subtitle_automation_runner import SubtitleAutomationRunner

    repo = SubtitleAutomationQueueRepository()
    repo.enqueue(
        wanted_item_id=77,
        file_path="/m/x.en.ass",
        target_language="de",
        task_type="sidecar_translate",
    )
    skipped = {"status": "skipped", "reason": "target_subtitle_exists", "error": "x.de.srt"}
    with (
        patch("db.wanted.get_wanted_item", return_value={"id": 77, "file_path": "/m/x.mkv"}),
        patch("wanted_search.process._fallback_translate_file", return_value=skipped),
    ):
        SubtitleAutomationRunner().process_one()

    assert repo.get_by_wanted_item(77)["state"] == "done"


class TestDuplicateBranch:
    def _dup(self, existing):
        from error_handler import DuplicateSubtitleError

        def save(*_a, **_kw):
            raise DuplicateSubtitleError(
                content_hash="h", existing_path=existing, attempted_path="a"
            )

        return save

    def test_a_duplicate_in_another_language_keeps_the_real_srt(self, tmp_path, fx):
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / "Show - S01E01.de.srt")
        other = _touch(tmp_path / "Show - S01E01.en.ass", _ASS)

        out = proc._try_target_ass_direct(_ctx(video, save=self._dup(other)))

        assert out["status"] == "skipped"
        assert (tmp_path / "Show - S01E01.de.srt").exists()
        assert not fx.upgrade.called

    def test_a_duplicate_of_the_target_ass_retires_the_srt(self, tmp_path, fx):
        from wanted_search import process as proc

        video = tmp_path / "Show - S01E01.mkv"
        _touch(tmp_path / "Show - S01E01.de.srt")
        target = _touch(tmp_path / "Show - S01E01.de.ass", _ASS)

        out = proc._try_target_ass_direct(_ctx(video, save=self._dup(target)))

        assert out["status"] == "duplicate_skipped"
        assert not (tmp_path / "Show - S01E01.de.srt").exists()


def test_a_result_declared_ass_that_holds_srt_is_no_upgrade(tmp_path, fx):
    from wanted_search import process as proc

    video = tmp_path / "Show - S01E06.mkv"
    _touch(tmp_path / "Show - S01E06.de.srt", b"1\n00:00:01,000 --> 00:00:02,000\nEcht\n")
    ctx = _ctx(video, content=_SRT, fmt=SubtitleFormat.ASS)

    assert proc._try_target_ass_direct(ctx) is None
    assert (tmp_path / "Show - S01E06.de.srt").read_bytes().endswith(b"Echt\n")


@pytest.mark.parametrize("duplicate", [False, True])
@pytest.mark.parametrize("score", [0, 150])
@pytest.mark.parametrize("change", ["new_alias", "same_path", "previously_absent"])
def test_only_the_srt_checked_before_save_can_be_retired(tmp_path, fx, change, score, duplicate):
    from error_handler import DuplicateSubtitleError
    from subtitle_filename import find_existing_bak
    from wanted_search import process as proc

    video = tmp_path / "Show.mkv"
    old = tmp_path / "Show.GER.SRT"
    if change != "previously_absent":
        _touch(old)
    incoming = old if change == "same_path" else tmp_path / "Show.de.srt"
    edited = _SRT.replace(b"Hallo", b"Adieu")

    def save(result, output_path, **_kwargs):
        timestamp = old.stat() if old.exists() else None
        incoming.write_bytes(edited)
        if timestamp:
            os.utime(incoming, ns=(timestamp.st_atime_ns, timestamp.st_mtime_ns))
        Path(output_path).write_bytes(result.content)
        if duplicate:
            raise DuplicateSubtitleError("hash", output_path, output_path)
        return output_path

    ctx = _ctx(video, save=save)
    ctx["current_score"] = score
    out = proc._try_target_ass_direct(ctx)
    assert out["status"] == ("duplicate_skipped" if duplicate else "found")
    assert incoming.read_bytes() == edited
    assert find_existing_bak(str(incoming)) is None
    if change == "new_alias":
        assert not old.exists()
        assert Path(find_existing_bak(str(old))).read_bytes() == _SRT
        fx.upgrade.assert_called_once()
    else:
        fx.backup.assert_not_called()
        fx.upgrade.assert_not_called()
        if not duplicate:
            assert out["upgraded"] is False
            assert fx.download.call_args.kwargs["upgraded_from_id"] is None


def test_change_during_upgrade_evaluation_is_kept(tmp_path, fx):
    from wanted_search import process as proc

    old = tmp_path / "Show.de.srt"
    _touch(old)

    def evaluate(*_args, **_kwargs):
        old.write_bytes(b"edited")
        return True, "format upgrade"

    fx.judge.side_effect = evaluate
    proc._try_target_ass_direct(_ctx(tmp_path / "Show.mkv"))
    assert old.read_bytes() == b"edited"
    fx.backup.assert_not_called()
    fx.upgrade.assert_not_called()


def test_zero_score_does_not_skip_the_user_modified_guard(tmp_path, fx):
    from wanted_search import process as proc

    old = tmp_path / "Show.ger.srt"
    _touch(old)
    fx.guard.return_value = True
    ctx = _ctx(tmp_path / "Show.mkv")
    ctx["current_score"] = 0
    assert proc._try_target_ass_direct(ctx)["status"] == "skipped"
    assert old.read_bytes() == _SRT
    ctx["manager"].save_subtitle.assert_not_called()


@pytest.mark.parametrize("failure", ["error", "missing", "corrupt", "edited"])
def test_retirement_requires_a_backup_of_the_approved_bytes(tmp_path, fx, failure):
    from wanted_search import process as proc

    old = tmp_path / "Show.de.srt"
    _touch(old)

    def backup(_path):
        if failure == "error":
            raise OSError("disk full")
        if failure == "missing":
            return None
        if failure == "edited":
            old.write_bytes(b"edited")
        return _touch(tmp_path / "Show.de.bak.srt", b"corrupt" if failure == "corrupt" else _SRT)

    fx.backup.side_effect = backup
    out = proc._try_target_ass_direct(_ctx(tmp_path / "Show.mkv"))
    assert old.read_bytes() == (b"edited" if failure == "edited" else _SRT)
    assert out["status"] == "found"
    assert not out["upgraded"]
    assert fx.download.call_args.kwargs["upgraded_from_id"] is None
    fx.upgrade.assert_not_called()


def test_recording_an_upgrade_never_removes_an_unverified_subtitle(tmp_path):
    from wanted_search import score_selector

    old = tmp_path / "Show.de.srt"
    _touch(old)
    with (
        patch("translator.get_output_path_for_lang", return_value=str(old)),
        patch.object(score_selector, "record_upgrade") as record,
    ):
        score_selector.record_format_upgrade(str(tmp_path / "Show.mkv"), "srt", 10, "ass", 90, "p")
    record.assert_called_once()
    assert old.read_bytes() == _SRT


def test_upgrade_preserves_the_current_version_in_addition_to_the_oldest_backup(tmp_path, fx):
    from services.subtitle_versions import list_versions
    from subtitle_filename import bak_path_for
    from wanted_search import process as proc

    old = _touch(tmp_path / "Show.GER.SRT")
    original = Path(bak_path_for(old))
    original.parent.mkdir(parents=True)
    original.write_bytes(b"first version")
    out = proc._try_target_ass_direct(_ctx(tmp_path / "Show.mkv"))
    assert out["upgraded"] is True
    assert fx.download.call_args.kwargs["upgraded_from_id"] == 42
    assert not Path(old).exists()
    assert original.read_bytes() == b"first version"
    (version,) = list_versions(old)
    assert Path(version).read_bytes() == _SRT


@pytest.mark.parametrize("successor", ["missing", "empty", "wrong_format"])
def test_upgrade_requires_a_saved_ass_before_retiring_the_srt(tmp_path, fx, successor):
    from wanted_search import process as proc

    old = tmp_path / "Show.ger.srt"
    _touch(old)

    def save(result, output_path, **_kwargs):
        if successor == "empty":
            Path(output_path).touch()
        elif successor == "wrong_format":
            return _touch(tmp_path / "Show.de.srt")
        return output_path

    out = proc._try_target_ass_direct(_ctx(tmp_path / "Show.mkv", save=save))
    assert old.read_bytes() == _SRT
    assert out["upgraded"] is False
    fx.upgrade.assert_not_called()


def test_upgrade_refuses_an_unreadable_srt_before_save(tmp_path, fx):
    from wanted_search import process as proc

    old = tmp_path / "Show.ger.srt"
    _touch(old)
    ctx = _ctx(tmp_path / "Show.mkv")
    with patch("utils.file_revision.file_sha256", side_effect=PermissionError()):
        out = proc._try_target_ass_direct(ctx)
    assert out["status"] == "skipped"
    assert old.read_bytes() == _SRT
    ctx["manager"].save_subtitle.assert_not_called()
