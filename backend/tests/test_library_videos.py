"""The audits enumerate the library, not the wanted list (prod 2026-12).

'Can a Boy-Girl Friendship Survive' had no wanted rows at all: German present,
English satisfied by an embedded track. Both audits must still see its episodes.
"""

from __future__ import annotations

import random
from unittest.mock import patch

import pytest

from services import duplicate_dialogue_audit as dup
from services import language_agreement_audit as agree
from services import library_videos as lib
from tests.test_duplicate_dialogue_audit import _ass
from tests.test_language_agreement_embedded import _srt, _stream, _times, _Tracks


class FakeSonarr:
    def __init__(self, series, files):
        self._series, self._files = series, files

    def list_series(self):
        return self._series

    def get_episode_files_by_series(self, series_id):
        return {i: {"id": i, "path": p} for i, p in enumerate(self._files.get(series_id, []), 1)}


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    dup.clear_cache()
    agree.clear_embedded_cache()
    lib.clear_cache()
    return tmp_path


def _sonarr(folder, names, *, files=True):
    videos = []
    for name in names:
        video = folder / f"{name}.mkv"
        video.write_bytes(b"x")
        videos.append(str(video))
    client = FakeSonarr(
        [{"id": 7, "title": "Show", "path": str(folder)}], {7: videos} if files else {}
    )
    return client, videos


def _patched(client):
    return (
        patch(
            "config.get_sonarr_instances", return_value=[{"name": "S1", "url": "u", "api_key": "k"}]
        ),
        patch("sonarr_client.get_sonarr_client", return_value=client),
    )


def test_a_series_without_wanted_rows_is_listed_from_sonarr(library):
    client, videos = _sonarr(library, ["Show - S01E01", "Show - S01E02"])
    a, b = _patched(client)
    with a, b:
        listing = lib.library_videos()
    assert sorted(v for vs in listing.values() for v in vs) == sorted(videos)


def test_the_series_folder_is_walked_when_sonarr_lists_no_files(library):
    client, videos = _sonarr(library, ["Show - S01E01", "Show - S01E02"], files=False)
    (library / "notes.txt").write_text("x")
    a, b = _patched(client)
    with a, b:
        listing = lib.library_videos()
    assert sorted(v for vs in listing.values() for v in vs) == sorted(videos)


def test_the_listing_is_cached_for_a_short_time(library):
    client, _ = _sonarr(library, ["Show - S01E01"])
    a, b = _patched(client)
    with a, b, patch.object(client, "list_series", wraps=client.list_series) as spy:
        lib.library_videos()
        lib.library_videos()
    assert spy.call_count == 1


def test_identical_german_ass_files_are_reported_without_any_wanted_row(library):
    client, videos = _sonarr(library, ["Show - S01E01", "Show - S01E02"])
    for v in videos:
        (library / (v.rsplit("/", 1)[1][:-4] + ".de.ass")).write_bytes(_ass(1))
    a, b = _patched(client)
    with a, b:
        (group,) = dup.scan_duplicate_dialogue().groups
    assert {m.video for m in group.members} == set(videos)


def test_a_sidecar_vs_embedded_case_is_reported_without_a_wanted_row(library):
    client, videos = _sonarr(library, ["Show - S01E01"])
    (library / "Show - S01E01.de.srt").write_bytes(_srt(_times(1)))
    a, b = _patched(client)
    with a, b, _Tracks([_stream(0, "eng")], {0: _times(2)}):
        (finding,) = agree.scan_language_agreement()
    assert finding.video == videos[0]
    assert finding.source_b == "embedded"


def test_instances_are_kept_apart_and_the_filter_picks_one(library):
    one, v1 = _sonarr(library, ["A - S01E01"])
    two = FakeSonarr([{"id": 7, "title": "Show", "path": str(library)}], {7: ["/m/B - S01E01.mkv"]})
    clients = {"S1": one, "S2": two}
    instances = [{"name": n, "url": "u", "api_key": "k"} for n in clients]
    with (
        patch("config.get_sonarr_instances", return_value=instances),
        patch("sonarr_client.get_sonarr_client", side_effect=lambda n=None: clients[n]),
    ):
        both = lib.library_videos()
        only = lib.library_videos(instance="S2")
    assert len(both) == 2  # same series id 7, two instances, two groups
    assert [v for vs in only.values() for v in vs] == ["/m/B - S01E01.mkv"]
    assert v1
    assert random  # keep the import used by the shared helpers


def test_iter_library_videos_yields_path_instance_series_and_episode(library):
    client, videos = _sonarr(library, ["Show - S01E01", "Show - S02E05"])
    a, b = _patched(client)
    with a, b:
        rows = list(lib.iter_library_videos())
        one = list(lib.iter_library_videos(series_id=7))
        none = list(lib.iter_library_videos(series_id=8))
        by_path = list(lib.iter_library_videos(path=videos[1]))
        folder = list(lib.iter_library_videos(path=str(library)))
    assert [(r.path, r.kind, r.series_id, r.season, r.episode) for r in rows] == [
        (videos[0], "sonarr", 7, 1, 1),
        (videos[1], "sonarr", 7, 2, 5),
    ]
    assert rows[0].instance is None  # the default instance
    assert len(one) == 2 and none == []
    assert [r.path for r in by_path] == [videos[1]]
    assert len(folder) == 2


def test_iter_library_videos_names_a_further_instance(library):
    one, _ = _sonarr(library, ["A - S01E01"])
    two = FakeSonarr([{"id": 3, "title": "B", "path": "/x"}], {3: ["/m/B - S01E01.mkv"]})
    clients = {"S1": one, "S2": two}
    instances = [{"name": n, "url": "u", "api_key": "k"} for n in clients]
    with (
        patch("config.get_sonarr_instances", return_value=instances),
        patch("sonarr_client.get_sonarr_client", side_effect=lambda n=None: clients[n]),
    ):
        rows = list(lib.iter_library_videos(instance="S2"))
    assert [(r.instance, r.series_id) for r in rows] == [("S2", 3)]
