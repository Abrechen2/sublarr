"""Trash, replacement and rollback must preserve any other writer's bytes."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from services import mt_sidecars, sidecar_trash
from services.subtitle_health.fixers import metadata_correction, quarantine_sidecar, rollback
from services.subtitle_upload import UploadError, save_manual_subtitle
from services.trash_actions import TrashBatch


def _change_same_stamp(path):
    before = path.stat()
    path.write_bytes(b"X" * before.st_size)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def test_restore_refuses_edited_trash_content(tmp_path):
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"original")
    batch = TrashBatch(str(tmp_path))
    assert batch.move(str(path)) is None
    batch.close()
    backup = Path(batch.entries[0]["trashed"])
    _change_same_stamp(backup)

    assert sidecar_trash.batch_blockers(str(tmp_path), batch.batch_id) == ("changed", [str(path)])
    result = sidecar_trash.restore_batch(str(tmp_path), batch.batch_id)
    assert result["failed"] == 1
    assert backup.exists() and not path.exists()


def test_restore_keeps_unlisted_files_in_the_batch(tmp_path):
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"original")
    batch = TrashBatch(str(tmp_path))
    assert batch.move(str(path)) is None
    batch.close()
    extra = Path(batch.batch_dir) / "Other.en.srt"
    extra.write_bytes(b"other")
    result = sidecar_trash.restore_batch(str(tmp_path), batch.batch_id)
    assert result["restored"] == 1
    assert extra.read_bytes() == b"other"


def test_restore_does_not_discard_quality_file_on_conflict(tmp_path):
    path = tmp_path / "Show.en.srt"
    quality = tmp_path / "Show.en.srt.quality.json"
    path.write_bytes(b"old")
    quality.write_bytes(b"old quality")
    batch = TrashBatch(str(tmp_path))
    assert batch.move(str(path)) is None
    batch.close()
    quality.write_bytes(b"new quality")
    result = sidecar_trash.restore_batch(str(tmp_path), batch.batch_id)
    assert result["failed"] == 1
    assert not path.exists()
    assert quality.read_bytes() == b"new quality"
    assert (Path(batch.batch_dir) / quality.name).read_bytes() == b"old quality"


def test_trash_collision_with_broken_link(tmp_path):
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"original")
    folder = tmp_path / "trash"
    folder.mkdir()
    dest = folder / path.name
    dest.symlink_to(tmp_path / "missing")
    trashed, error = sidecar_trash.trash_sidecar(str(path), str(tmp_path), str(folder))
    assert error is None
    assert dest.is_symlink() and Path(trashed).read_bytes() == b"original"


def test_trash_refuses_a_linked_batch(tmp_path):
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"original")
    media = tmp_path / "media"
    media.mkdir()
    source = media / path.name
    source.write_bytes(b"other")
    batch = media / ".sublarr_trash"
    batch.symlink_to(tmp_path)
    _, error = sidecar_trash.trash_sidecar(str(source), str(media), str(batch))
    assert error and source.read_bytes() == b"other"
    assert path.read_bytes() == b"original"


def test_flat_trash_never_overwrites_same_second(tmp_path):
    from remux import trash_non_target_sidecars

    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.fr.srt"
    with patch("time.time", return_value=12345):
        for index in range(3):
            sidecar.write_text(str(index))
            assert trash_non_target_sidecars(str(video), {"de"}, str(tmp_path / "trash"))
    assert sorted(p.read_text() for p in (tmp_path / "trash").rglob("*.srt")) == ["0", "1", "2"]


def test_retired_mt_does_not_overwrite_new_quality_data(tmp_path):
    path = tmp_path / "Show.en.srt"
    backup = tmp_path / "retired.en.srt"
    backup.write_bytes(b"old")
    quality = tmp_path / "Show.en.srt.quality.json"
    retired_quality = tmp_path / "retired.en.srt.quality.json"
    retired_quality.write_bytes(b"old quality")
    quality.write_bytes(b"new quality")
    mt_sidecars.restore([(str(path), str(backup))])
    assert quality.read_bytes() == b"new quality"
    assert retired_quality.read_bytes() == b"old quality"


@pytest.mark.parametrize("kind", ["quarantine", "rename"])
@pytest.mark.parametrize("event", ["occupied", "edited"])
def test_direct_health_rollback_checks_source_and_destination(tmp_path, app_ctx, kind, event):
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"original")
    if kind == "quarantine":
        result = quarantine_sidecar.apply(str(path))
        backup = Path(result["quarantined_path"])
    else:
        result = metadata_correction.apply_sidecar_rename(str(path), new_lang="de")
        backup = Path(result["new_path"])
    if event == "occupied":
        path.write_bytes(b"other")
    else:
        _change_same_stamp(backup)
    assert not rollback.apply(result["fix_id"])["restored"]
    assert backup.exists()
    if event == "occupied":
        assert path.read_bytes() == b"other"
    else:
        assert not path.exists()


def test_manual_upload_aborts_if_trash_refuses(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.de.srt"
    sidecar.write_bytes(b"original")
    with (
        patch.object(sidecar_trash, "trash_sidecar", return_value=(str(sidecar), "locked")),
        pytest.raises(UploadError) as error,
    ):
        save_manual_subtitle(str(video), b"new", "srt", "de", None, True, [str(tmp_path)])
    assert error.value.status == 409
    assert sidecar.read_bytes() == b"original"


def test_manual_upload_never_replaces_a_file_that_landed_after_scan(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.de.srt"

    from utils.atomic_write import atomic_write_bytes

    def simultaneous_save(path, data, **kwargs):
        sidecar.write_bytes(b"other")
        atomic_write_bytes(path, data, **kwargs)

    with (
        patch("utils.atomic_write.atomic_write_bytes", side_effect=simultaneous_save),
        pytest.raises(UploadError) as error,
    ):
        save_manual_subtitle(str(video), b"new", "srt", "de", None, True, [str(tmp_path)])
    assert error.value.status == 409
    assert sidecar.read_bytes() == b"other"


def test_manual_upload_refuses_an_existing_alias(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.DEU.SRT"
    sidecar.write_bytes(b"original")
    with pytest.raises(UploadError) as error:
        save_manual_subtitle(str(video), b"new", "srt", "de", None, False, [str(tmp_path)])
    assert error.value.status == 409
    assert not (tmp_path / "Show.de.srt").exists()


def test_stale_health_finding_does_not_remove_replacement(tmp_path, app_ctx):
    from services.subtitle_health.apply import apply_fix
    from services.subtitle_health.raw_io import md5_bytes

    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"edited")
    finding = {"target_kind": "sidecar", "target_path": str(path), "raw_hash": md5_bytes(b"before")}
    with patch("services.subtitle_health.store.get_finding", return_value=finding):
        assert not apply_fix(7, "quarantine_sidecar")["changed"]
    assert path.read_bytes() == b"edited"


def test_requeue_refuses_a_competing_edit_after_it_writes_the_manifest(
    tmp_path, app_ctx, monkeypatch
):
    import hashlib

    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path))
    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"before")
    expected = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()}
    write_manifest = sidecar_trash.write_manifest

    def race(*args, **kwargs):
        write_manifest(*args, **kwargs)
        _change_same_stamp(path)

    with patch.object(sidecar_trash, "write_manifest", side_effect=race):
        assert not sidecar_trash.trash_batch([str(path)], expected_sha256=expected)
    assert path.read_bytes() == b"XXXXXX"


def test_remux_health_fix_refuses_edit_during_remux(tmp_path, app_ctx):
    from services.subtitle_health.fixers import remux_track

    video = tmp_path / "Show.mkv"
    video.write_bytes(b"before")

    def concurrent_edit(*args):
        _change_same_stamp(video)
        return True

    with (
        patch.object(
            remux_track,
            "_mkvmerge_identify",
            return_value={"tracks": [{"id": 0, "type": "subtitles"}]},
        ),
        patch.object(remux_track, "extract_track_raw", return_value=b"SRT"),
        patch.object(remux_track, "_run_mkvmerge_replace", side_effect=concurrent_edit),
        patch.object(remux_track, "_make_backup", return_value=str(tmp_path / "backup")),
    ):
        result = remux_track.apply(str(video), sub_index=0, codec="srt", lang="de")
    assert result["changed"] is False
    assert video.read_bytes() == b"XXXXXX"


def test_direct_rollback_wont_discard_an_edited_repair(tmp_path, app_ctx):
    from services.subtitle_health.fixers import repair_escapes

    path = tmp_path / "Show.en.srt"
    path.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nA\\NB\n")
    result = repair_escapes.apply_to_sidecar(str(path), "srt")
    assert result["changed"]
    _change_same_stamp(path)
    assert not rollback.apply(result["fix_id"])["restored"]


@pytest.mark.parametrize(
    ("keep", "suffix"), [("zh-hans", "CHI.sdh"), ("zh", "zhs"), ("de", "de-AT"), ("en", "unknown")]
)
def test_flat_cleanup_protects_language_variants_and_unknown_names(tmp_path, keep, suffix):
    from remux import trash_non_target_sidecars

    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / f"Show.{suffix}.srt"
    sidecar.write_bytes(b"keep")
    assert not trash_non_target_sidecars(str(video), {keep}, str(tmp_path / "trash"))
    assert sidecar.exists()


def test_health_extract_skips_occupied_alias(tmp_path, app_ctx):
    from services.subtitle_health.fixers import extract_clean_sidecar

    video = tmp_path / "Show.mkv"
    video.touch()
    (tmp_path / "Show.DEU.SRT").write_bytes(b"manual")
    with patch.object(extract_clean_sidecar, "extract_track_raw", return_value=b"SRT"):
        result = extract_clean_sidecar.apply(str(video), sub_index=0, codec="srt", lang="de")
    assert not result["changed"]
    assert not (tmp_path / "Show.de.srt").exists()


def test_upload_leaves_intervening_manual_data_during_trash(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.de.srt"
    sidecar.write_bytes(b"old")
    write = sidecar_trash.write_manifest

    def change_file(*args, **kwargs):
        write(*args, **kwargs)
        if sidecar.exists():
            _change_same_stamp(sidecar)

    with (
        patch.object(sidecar_trash, "write_manifest", side_effect=change_file),
        pytest.raises(UploadError) as err,
    ):
        save_manual_subtitle(str(video), b"new", "srt", "de", None, True, [str(tmp_path)])
    assert err.value.status == 409
    assert sidecar.read_bytes() == b"XXX"


def test_upload_restores_old_file_after_write_failure(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "Show.de.srt"
    sidecar.write_bytes(b"old")
    from utils.atomic_write import atomic_write_bytes

    def fail_upload(path, data, **kwargs):
        if path == str(sidecar):
            raise OSError("disk full")
        atomic_write_bytes(path, data, **kwargs)

    with (
        patch("utils.atomic_write.atomic_write_bytes", side_effect=fail_upload),
        pytest.raises(UploadError) as err,
    ):
        save_manual_subtitle(str(video), b"new", "srt", "de", None, True, [str(tmp_path)])
    assert err.value.status == 500
    assert sidecar.read_bytes() == b"old"


def test_a_manifest_cannot_take_a_subtitle_out_of_another_batch(tmp_path):
    import json

    path = tmp_path / "Show.en.srt"
    batch = tmp_path / ".sublarr_trash" / "first"
    batch.mkdir(parents=True)
    backup = batch.parent / "other" / path.name
    backup.parent.mkdir()
    backup.write_bytes(b"other")
    (batch / "manifest.json").write_text(
        json.dumps({"files": [{"original": str(path), "trashed": str(backup)}]})
    )
    result = sidecar_trash.restore_batch(str(tmp_path), "first")
    assert result["failed"] == 1
    assert backup.exists() and not path.exists()


def test_restore_never_follows_a_symlinked_trash_root(tmp_path):
    import json

    media = tmp_path / "media"
    media.mkdir()
    path = media / "Show.en.srt"
    external = tmp_path / "elsewhere"
    batch = external / "batch"
    batch.mkdir(parents=True)
    backup = batch / path.name
    backup.write_bytes(b"foreign")
    (batch / "manifest.json").write_text(
        json.dumps({"files": [{"original": str(path), "trashed": str(backup)}]})
    )
    (media / ".sublarr_trash").symlink_to(external)
    result = sidecar_trash.restore_batch(str(media), "batch")
    assert result is None or result["failed"] == 1
    assert backup.exists() and not path.exists()


def test_rename_does_not_create_an_existing_alias(tmp_path, app_ctx):
    source = tmp_path / "Show.en.srt"
    existing = tmp_path / "Show.DEU.SRT"
    source.write_bytes(b"src")
    existing.write_bytes(b"manual")
    result = metadata_correction.apply_sidecar_rename(str(source), new_lang="de")
    assert not result["changed"]
    assert existing.read_bytes() == b"manual" and source.read_bytes() == b"src"


def test_manual_upload_guards_case_only_stem(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    sidecar = tmp_path / "show.DEU.SRT"
    sidecar.write_bytes(b"other")
    with pytest.raises(UploadError) as err:
        save_manual_subtitle(str(video), b"new", "srt", "de", None, True, [str(tmp_path)])
    assert err.value.status == 409
    assert sidecar.read_bytes() == b"other"
    assert not (tmp_path / "Show.de.srt").exists()
