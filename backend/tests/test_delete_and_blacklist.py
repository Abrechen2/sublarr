""" "Delete and blacklist" blocks exactly the download whose file is gone (#171)."""

import os
from pathlib import Path

import pytest

from db.blacklist import get_blacklist_entries
from db.providers import record_subtitle_download
from tests.file_faults import no_writes_in
from tests.test_action_undo_files import media  # noqa: F401 — fixture

_SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"


@pytest.fixture
def episode(client, media):  # noqa: F811
    video = Path(media) / "Show - S01E01.mkv"
    video.write_bytes(b"video")

    def add(suffix, *, provider="opensubtitles", kind="full", language="en"):
        path = video.with_name(f"{video.stem}.{suffix}")
        path.write_text(_SRT + suffix)
        with client.application.app_context():
            record_subtitle_download(
                provider,
                f"id-{suffix}",
                language,
                suffix.rsplit(".", 1)[1],
                str(video),
                90,
                subtitle_type=kind,
            )
        return str(path)

    return add


def _delete(client, path):
    answer = client.delete("/api/v1/library/subtitles", json={"paths": [path], "blacklist": True})
    with client.application.app_context():
        blocked = [e["subtitle_id"] for e in get_blacklist_entries()["data"]]
    return answer.get_json(), blocked


def test_a_file_that_could_not_be_moved_is_not_blacklisted(client, episode):
    path = episode("en.srt")
    # What a read-only season folder answers; file modes would not stop a root test run.
    with no_writes_in(Path(path).parent):
        body, blocked = _delete(client, path)
    assert os.path.exists(path)
    assert body["deleted"] == [] and len(body["failed"]) == 1
    assert blocked == []


@pytest.mark.parametrize("kind", ["forced", "hi", "sdh"])
def test_a_variant_blacklists_its_own_download(client, episode, kind):
    main = episode("en.srt")
    path = episode(f"en.{kind}.srt", kind=kind)
    body, blocked = _delete(client, path)
    assert body["blacklisted"] == [path]
    assert blocked == [f"id-en.{kind}.srt"]
    assert os.path.exists(main)


def test_a_variant_without_a_download_leaves_the_main_track_unblocked(client, episode):
    main = episode("en.srt")
    path = main.replace(".en.srt", ".en.forced.srt")
    Path(path).write_text(_SRT)
    body, blocked = _delete(client, path)
    assert body["deleted"] == body["not_blacklisted"] == [path]
    assert blocked == []


def test_an_upload_is_reported_as_not_blacklisted(client, episode):
    path = episode("en.forced.srt", provider="manual", kind="forced")
    body, blocked = _delete(client, path)
    assert body["not_blacklisted"] == [path] and blocked == []


def test_a_plain_subtitle_still_blacklists_its_download(client, episode):
    path = episode("en.srt")
    body, blocked = _delete(client, path)
    assert body["blacklisted"] == [path] and blocked == ["id-en.srt"]
