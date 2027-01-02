"""Tests for streaming enumeration of sweep candidates."""

import os

import pytest

from services.foreign_tracks.enumerate import (
    iter_video_files,
    sweep_stale_temp_files,
)

NOW = 1_000_000.0


def _touch(path, size=10, mtime=NOW - 10_000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"x" * size)
    os.utime(path, (mtime, mtime))


def test_yields_video_files_with_size_and_mtime(tmp_path):
    _touch(str(tmp_path / "Show" / "ep.mkv"), size=42)
    found = list(iter_video_files(str(tmp_path), [], [], min_age_s=0, now=NOW))
    assert len(found) == 1
    path, size, _mtime = found[0]
    assert path.endswith("ep.mkv")
    assert size == 42


def test_non_video_files_are_ignored(tmp_path):
    _touch(str(tmp_path / "Show" / "ep.srt"))
    assert list(iter_video_files(str(tmp_path), [], [], min_age_s=0, now=NOW)) == []


def test_exclude_prunes_the_directory_during_traversal(tmp_path):
    _touch(str(tmp_path / "_SAbnzbd" / "incoming.mkv"))
    _touch(str(tmp_path / "Show" / "ep.mkv"))
    found = list(iter_video_files(str(tmp_path), [], ["_SAbnzbd"], min_age_s=0, now=NOW))
    assert [os.path.basename(p) for p, _, _ in found] == ["ep.mkv"]


def test_include_limits_traversal_to_the_named_subtrees(tmp_path):
    _touch(str(tmp_path / "_Filme" / "movie.mkv"))
    _touch(str(tmp_path / "_Anime" / "ep.mkv"))
    found = list(iter_video_files(str(tmp_path), ["_Filme"], [], min_age_s=0, now=NOW))
    assert [os.path.basename(p) for p, _, _ in found] == ["movie.mkv"]


def test_exclude_beats_include(tmp_path):
    _touch(str(tmp_path / "_Filme" / "staging" / "x.mkv"))
    found = list(
        iter_video_files(str(tmp_path), ["_Filme"], ["_Filme/staging"], min_age_s=0, now=NOW)
    )
    assert found == []


def test_remux_temp_leftovers_are_never_enumerated(tmp_path):
    """A SIGKILL leaves the remux work file behind carrying the real video
    suffix. Enumerating it would probe and possibly remux a corpse."""
    _touch(str(tmp_path / "Show" / ".sublarr-remux-ab12cd34.mkv"))
    _touch(str(tmp_path / "Show" / "tmpab12cd_4.mkv"))  # a remux before the prefix existed
    _touch(str(tmp_path / "Show" / "ep.mkv"))
    found = list(iter_video_files(str(tmp_path), [], [], min_age_s=0, now=NOW))
    assert [os.path.basename(p) for p, _, _ in found] == ["ep.mkv"]


def test_a_video_that_only_starts_with_tmp_is_a_normal_candidate(tmp_path):
    for name in ("tmp.mkv", "tmp_2024.mkv", "TMP2_Directors_Cut.mkv"):
        _touch(str(tmp_path / "Films" / name))
    found = list(iter_video_files(str(tmp_path), [], [], min_age_s=0, now=NOW))
    assert len(found) == 3


def test_files_younger_than_the_minimum_age_are_skipped(tmp_path):
    """An import still being written must not be probed mid-write."""
    _touch(str(tmp_path / "Show" / "fresh.mkv"), mtime=NOW - 60)
    _touch(str(tmp_path / "Show" / "settled.mkv"), mtime=NOW - 10_000)
    found = list(iter_video_files(str(tmp_path), [], [], min_age_s=600, now=NOW))
    assert [os.path.basename(p) for p, _, _ in found] == ["settled.mkv"]


def test_sweep_stale_temp_files_removes_only_old_corpses(tmp_path):
    old = tmp_path / "Show" / ".sublarr-remux-old.mkv"
    fresh = tmp_path / "Show" / ".sublarr-remux-fresh.mkv"
    _touch(str(old), mtime=NOW - 200_000)
    _touch(str(fresh), mtime=NOW - 60)
    assert sweep_stale_temp_files(str(tmp_path), max_age_s=86_400, now=NOW) == 1
    assert fresh.exists()
    assert not old.exists()


@pytest.mark.parametrize(
    "name",
    [
        "tmp_2024.mkv",
        "tmp.mkv",
        "TMP2.mp4",
        "tmpab12cd_4.mkv",  # exactly what mkstemp makes, and still not provably ours
        "episode.mkv",
        ".sublarr-remux-notes.txt",
    ],
)
def test_sweep_never_deletes_a_file_that_is_not_provably_ours(tmp_path, name):
    """The sweep walks the whole library and its delete is final."""
    path = tmp_path / "Show" / name
    _touch(str(path), mtime=NOW - 200_000)
    assert sweep_stale_temp_files(str(tmp_path), max_age_s=86_400, now=NOW) == 0
    assert path.exists()
