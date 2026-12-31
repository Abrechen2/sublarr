"""Rewriting a sidecar requires a verified copy, never a move of the active file."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import subtitle_timing
from services.subtitle_health import store
from services.subtitle_health.fixers import (
    common,
    reencode,
    repair_escapes,
    rollback,
    shift_timing,
    trash_sidecar,
)
from tests.test_subtitle_timing import _speech, _srt, _translation_of


@pytest.fixture(params=[reencode, repair_escapes, shift_timing])
def rewrite(tmp_path, request):
    path = tmp_path / "Show.S01E01.de.srt"
    data = _srt(_translation_of(_speech(), offset=6))
    fixer = request.param
    args = ()
    if fixer is reencode:
        data = b"\xef\xbb\xbf" + data
    elif fixer is repair_escapes:
        data = data.replace(b"Line ", b"Line\\N")
        args = ("srt",)
    else:
        args = (str(tmp_path / "Show.S01E01.mkv"),)
    path.write_bytes(data)
    with (
        patch("config.get_settings", return_value=SimpleNamespace(media_path=str(tmp_path))),
        patch.object(
            subtitle_timing,
            "find_reference",
            return_value=subtitle_timing.Reference(_speech(), True, "embedded"),
        ),
        patch.object(store, "record_fix", return_value=1) as record,
    ):
        yield path, data, fixer, lambda: fixer.apply_to_sidecar(str(path), *args), record


def test_rewrite_keeps_original_for_rollback_without_moving_metadata(rewrite):
    path, original, _, apply, record = rewrite
    quality = Path(str(path) + ".quality.json")
    quality.write_bytes(b"{}")
    with patch("db.library.delete_download_record") as delete:
        assert apply()["changed"]
        delete.assert_not_called()
    assert path.read_bytes() != original
    assert quality.read_bytes() == b"{}"
    stored = record.call_args.kwargs
    backup = Path(stored["trashed_original_path"])
    assert backup.read_bytes() == original
    assert not backup.is_symlink()
    with patch.object(store, "get_fix", return_value=stored):
        assert rollback.apply(1)["restored"]
    assert path.read_bytes() == original


def test_write_failure_leaves_the_active_revision_and_a_verified_copy(rewrite):
    path, original, fixer, apply, record = rewrite
    with (
        patch.object(fixer, "atomic_write_bytes", side_effect=OSError("no space")),
        pytest.raises(OSError),
    ):
        apply()
    assert path.read_bytes() == original
    copies = list((path.parent / ".sublarr_trash" / "subtitle_health").glob("*.srt"))
    assert len(copies) == 1 and copies[0].read_bytes() == original
    record.assert_not_called()


def test_refuse_a_damaged_backup(rewrite):
    path, original, _, apply, record = rewrite
    with patch.object(
        common,
        "atomic_write_bytes",
        side_effect=lambda dst, _data, **_kw: Path(dst).write_bytes(b"short"),
    ):
        assert not apply()["changed"]
    assert path.read_bytes() == original
    record.assert_not_called()


@pytest.mark.parametrize("event", ["edit", "replace", "link"])
def test_revalidate_input_after_backup(rewrite, event):
    path, original, fixer, apply, record = rewrite
    prior_backup = fixer.backup_sidecar
    replacement = path.with_suffix(".source")
    replacement.write_bytes(original)

    def change_file(filename):
        copy = prior_backup(filename)
        if event == "edit":
            path.write_bytes(b"external edit")
        elif event == "replace":
            replacement.replace(path)
        else:
            link = path.with_suffix(".link")
            link.symlink_to(replacement)
            link.replace(path)
        return copy

    with patch.object(fixer, "backup_sidecar", side_effect=change_file):
        assert not apply()["changed"]
    assert path.read_bytes() == (b"external edit" if event == "edit" else original)
    assert path.is_symlink() == (event == "link")
    record.assert_not_called()


def test_refuse_symlinked_source_or_backup_directory(rewrite):
    path, original, _, apply, record = rewrite
    source = path.with_suffix(".source")
    path.replace(source)
    path.symlink_to(source)
    assert not apply()["changed"]
    source.replace(path)
    alternate = path.parent / "other"
    alternate.mkdir()
    (path.parent / ".sublarr_trash").symlink_to(alternate, target_is_directory=True)
    assert not apply()["changed"]
    assert not list(alternate.iterdir())
    assert path.read_bytes() == original
    record.assert_not_called()


def test_intentional_trash_still_moves_the_file(tmp_path):
    path = tmp_path / "Show.de.srt"
    path.write_bytes(b"discarded")
    with (
        patch("config.get_settings", return_value=SimpleNamespace(media_path=str(tmp_path))),
        patch("db.library.delete_download_record"),
        patch.object(store, "record_fix", return_value=1),
    ):
        result = trash_sidecar.apply(str(path))
    assert result["changed"] and not path.exists()
    assert Path(result["trashed_path"]).read_bytes() == b"discarded"


def test_rollback_does_not_restore_a_symlink_as_the_original(rewrite):
    path, original, _, apply, record = rewrite
    assert apply()["changed"]
    fixed = path.read_bytes()
    stored = record.call_args.kwargs
    backup = Path(stored["trashed_original_path"])
    moved = backup.with_suffix(".source")
    backup.replace(moved)
    backup.symlink_to(moved)
    with patch.object(store, "get_fix", return_value=stored):
        assert not rollback.apply(1)["restored"]
    assert path.read_bytes() == fixed
    assert moved.read_bytes() == original


def test_intervening_edit_during_temp_write_wins(rewrite):
    from utils import atomic_write

    path, _original, _fixer, apply, record = rewrite
    make_readable = atomic_write._make_world_readable

    def edit_after_flush(temporary):
        make_readable(temporary)
        if Path(temporary).parent == path.parent:
            path.write_bytes(b"edited externally")

    with patch.object(atomic_write, "_make_world_readable", side_effect=edit_after_flush):
        assert not apply()["changed"]
    assert path.read_bytes() == b"edited externally"
    record.assert_not_called()
