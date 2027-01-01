"""Libraries built from symlinks: read through a link, never write or delete through it."""

import os
from unittest.mock import patch

import pytest

from tests.sidecar_samples import ass, save_download, srt


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    """``store`` holds the real files, ``lib`` is what the media server sees."""
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path))
    for name in ("store", "lib"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def linked_video(library):
    (library / "store/a.mkv").write_bytes(b"video")
    video = library / "lib/Film.mkv"
    video.symlink_to(library / "store/a.mkv")
    return video


def test_linked_sidecar_satisfies_its_language(library):
    from translator import detect_existing_target_for_lang, find_existing_target_file

    video = library / "lib/Film.mkv"
    video.write_bytes(b"video")
    (library / "store/a.srt").write_text(srt(3))
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(library / "store/a.srt")
    assert detect_existing_target_for_lang(str(video), "de") == "srt"
    assert find_existing_target_file(str(video), "de", "srt") == str(sidecar)


def test_dangling_link_does_not_satisfy_a_language(library):
    from translator import detect_existing_target_for_lang

    (library / "lib/Film.mkv").write_bytes(b"video")
    (library / "lib/Film.de.srt").symlink_to(library / "store/missing.srt")
    assert detect_existing_target_for_lang(str(library / "lib/Film.mkv"), "de") is None


def test_sidecar_finds_its_linked_video(linked_video):
    from providers.download_manager import _video_for_sidecar

    sidecar = linked_video.with_name("Film.de.srt")
    sidecar.write_text(srt(3))
    assert _video_for_sidecar(str(sidecar)) == str(linked_video)


def test_download_record_is_found_beside_a_linked_video(linked_video):
    from db.providers import record_subtitle_download
    from services.foreign_tracks.sidecars import _identify

    sidecar = linked_video.with_name("Film.de.srt")
    sidecar.write_text(srt(3))
    record_subtitle_download("os", "1", "de", "srt", str(linked_video), 90)
    assert _identify(str(sidecar)) is not None


def test_short_download_is_refused_beside_a_full_track_of_a_linked_video(linked_video):
    linked_video.with_name("Film.de.ass").write_text(ass(300))
    with pytest.raises(Exception, match="(?i)dialogue|cues|lines"):
        save_download(linked_video.with_name("Film.de.srt"), srt(5))


def test_linked_video_can_be_probed_for_track_removal(linked_video):
    from services.embedded_extractor import probe_for_removal

    with patch("remux.get_media_streams", return_value={"streams": []}):
        probe_for_removal(str(linked_video))


def test_video_revision_changes_when_the_link_points_elsewhere(linked_video):
    from utils.file_revision import video_revision

    before = video_revision(str(linked_video))
    other = linked_video.parent.parent / "store/b.mkv"
    other.write_bytes(b"other")
    linked_video.unlink()
    linked_video.symlink_to(other)
    assert video_revision(str(linked_video)) != before


@pytest.mark.parametrize("relative", [False, True])
def test_container_backup_of_a_linked_video_holds_the_video(linked_video, relative):
    import remux

    source = linked_video.parent.parent / "store/a.mkv"
    if relative:
        linked_video.unlink()
        linked_video.symlink_to("../store/a.mkv")
    backup = remux._make_backup(str(linked_video), False, str(linked_video.parent.parent / "bak"))
    assert not os.path.islink(backup)
    assert os.path.samefile(backup, source) or open(backup, "rb").read() == b"video"


def test_download_replaces_the_link_and_keeps_the_file_behind_it(library):
    from services.subtitle_restore import find_existing_bak

    (library / "lib/Film.mkv").write_bytes(b"video")
    stored = library / "store/a.srt"
    stored.write_text(srt(40, "old"))
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(stored)
    assert save_download(sidecar, srt(40)) == str(sidecar)
    assert not sidecar.is_symlink()
    assert "Welt" in sidecar.read_text()
    assert stored.read_text() == srt(40, "old")
    with open(find_existing_bak(str(sidecar)), encoding="utf-8") as backup:
        assert backup.read() == srt(40, "old")


def test_download_replaces_a_dangling_link(library):
    (library / "lib/Film.mkv").write_bytes(b"video")
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(library / "store/missing.srt")
    save_download(sidecar, srt(40))
    assert not sidecar.is_symlink()
    assert not (library / "store/missing.srt").exists()


def test_link_swapped_for_a_file_during_the_write_is_kept(library):
    from utils.atomic_write import atomic_write_bytes

    sidecar = library / "lib/Film.de.srt"
    sidecar.write_text("somebody else")
    with pytest.raises(OSError):
        atomic_write_bytes(str(sidecar), b"new", expected_link="/store/a.srt")
    assert sidecar.read_text() == "somebody else"


def test_translation_replaces_the_link_and_keeps_the_file_behind_it(library):
    import pysubs2

    from translator._helpers import save_translated_output

    (library / "lib/Film.mkv").write_bytes(b"video")
    stored = library / "store/a.srt"
    stored.write_text(srt(20, "old"))
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(stored)
    save_translated_output(pysubs2.SSAFile.from_string(srt(20)), str(sidecar), "srt")
    assert not sidecar.is_symlink()
    assert stored.read_text() == srt(20, "old")


def test_upload_replaces_the_link_and_keeps_the_file_behind_it(library):
    from services.subtitle_upload import save_manual_subtitle

    video = library / "lib/Film.mkv"
    video.write_bytes(b"video")
    stored = library / "store/a.srt"
    stored.write_text(srt(3, "old"))
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(stored)
    save_manual_subtitle(str(video), srt(3).encode(), "srt", "de", None, True, [str(library)])
    assert not sidecar.is_symlink()
    assert sidecar.read_text() == srt(3)
    assert stored.read_text() == srt(3, "old")


def test_trash_still_refuses_a_link(library):
    from services.trash_actions import trash_files

    stored = library / "store/a.srt"
    stored.write_text(srt(3))
    sidecar = library / "lib/Film.de.srt"
    sidecar.symlink_to(stored)
    batch, failed = trash_files([str(sidecar)])
    assert failed
    assert not batch.moved
    assert sidecar.is_symlink()


def _quarantine(path):
    from services.subtitle_health import store
    from services.subtitle_health.apply import apply_fix
    from services.subtitle_health.raw_io import md5_bytes

    finding = {
        "id": 1,
        "target_path": str(path),
        "target_kind": "sidecar",
        "lang": "de",
        "raw_hash": md5_bytes(path.read_bytes()),
    }
    with (
        patch.object(store, "get_finding", return_value=finding),
        patch.object(store, "record_fix", return_value=None),
        patch.object(store, "mark_finding"),
    ):
        return apply_fix(1, "quarantine_sidecar")


def test_health_fix_works_below_a_linked_folder_inside_the_media_folder(library):
    (library / "store/Show").mkdir()
    (library / "lib/Show").symlink_to(library / "store/Show")
    sidecar = library / "lib/Show/E1.de.srt"
    sidecar.write_text(srt(3))
    assert _quarantine(sidecar)["changed"]


@pytest.mark.parametrize(
    "linked, reason",
    [
        ("folder", "a linked folder leads outside the media folder"),
        ("file", "the file is a symbolic link"),
    ],
)
def test_health_fix_names_the_link_it_refuses(library, tmp_path_factory, linked, reason):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "E1.de.srt").write_text(srt(3))
    if linked == "folder":
        (library / "lib/Show").symlink_to(outside)
        sidecar = library / "lib/Show/E1.de.srt"
    else:
        sidecar = library / "lib/E1.de.srt"
        sidecar.symlink_to(outside / "E1.de.srt")
    assert _quarantine(sidecar) == {"changed": False, "reason": reason}
    assert (outside / "E1.de.srt").exists()
