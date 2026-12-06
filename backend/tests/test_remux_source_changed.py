"""A video replaced while it is remuxed is never overwritten by the remux of the old one.

A Sonarr upgrade can land during the minutes a remux takes; the layout of the new release may
be the same, so the verification alone cannot tell (found by review, 2026-12-06).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import remux
from remux import RemuxError


def _fake_remux(replace_source):
    def run(video_path, indices, output_path):
        with open(output_path, "wb") as fh:
            fh.write(b"remuxed old release")
        replace_source(video_path)

    return run


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "Show - S01E01.mkv"
    path.write_bytes(b"old release")
    return path


def _replace_by_new_file(path):
    new = path.with_name("incoming.mkv")
    new.write_bytes(b"new release, same layout")
    new.replace(path)


def _run(video, replace_source, target):
    with (
        patch("remux._detect_backend", return_value="mkvmerge"),
        patch("remux._which", return_value=True),
        patch(f"remux.{target}", _fake_remux(lambda p: replace_source(video))),
        patch("remux._verify"),
        patch("remux.check_hardlink_policy", return_value=True),
    ):
        return remux.remove_subtitle_streams(
            str(video), [(2, 0)], trash_dir=str(video.parent / ".sublarr")
        )


def test_a_video_replaced_during_the_remux_is_kept(video):
    with pytest.raises(RemuxError, match="changed while"):
        _run(video, _replace_by_new_file, "_remux_mkvmerge")
    assert video.read_bytes() == b"new release, same layout"
    assert not list(video.parent.glob(".sublarr-remux*"))


def test_an_untouched_video_is_still_swapped(video):
    backup = _run(video, lambda p: None, "_remux_mkvmerge")
    assert backup
    assert video.read_bytes() == b"remuxed old release"
