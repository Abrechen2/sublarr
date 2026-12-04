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

    def get_series_by_id(self, series_id):
        return next((s for s in self._series if s["id"] == series_id), None)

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


# --- review 5 #14: a single-series or single-video scope must not list the library ------


class CountingSonarr(FakeSonarr):
    def __init__(self, series, files):
        super().__init__(series, files)
        self.file_requests: list[int] = []
        self.list_requests = 0

    def list_series(self):
        self.list_requests += 1
        return super().list_series()

    def get_episode_files_by_series(self, series_id):
        self.file_requests.append(series_id)
        return super().get_episode_files_by_series(series_id)


def _three_series(root):
    series, files = [], {}
    for sid in (7, 8, 9):
        folder = root / f"Show{sid}"
        folder.mkdir()
        video = folder / f"Show{sid} - S01E01.mkv"
        video.write_bytes(b"x")
        series.append({"id": sid, "title": f"Show{sid}", "path": str(folder)})
        files[sid] = [str(video)]
    return CountingSonarr(series, files), files


def test_a_series_scope_asks_sonarr_for_that_series_only(library):
    client, files = _three_series(library)
    a, b = _patched(client)
    with a, b:
        rows = list(lib.iter_library_videos(series_id=8))
    assert [r.path for r in rows] == files[8]
    assert client.file_requests == [8] and client.list_requests == 0


def test_a_video_scope_asks_for_the_series_that_holds_the_file(library):
    client, files = _three_series(library)
    a, b = _patched(client)
    with a, b:
        rows = list(lib.iter_library_videos(path=files[9][0]))
    assert [r.path for r in rows] == files[9]
    assert client.file_requests == [9]


def test_a_folder_scope_covers_the_series_below_it_and_no_other(library):
    client, files = _three_series(library)
    other = library.parent / "elsewhere"
    client._series.append({"id": 10, "title": "Far", "path": str(other)})
    a, b = _patched(client)
    with a, b:
        rows = list(lib.iter_library_videos(path=str(library)))
    assert sorted(r.path for r in rows) == sorted(v for vs in files.values() for v in vs)
    assert sorted(client.file_requests) == [7, 8, 9]


def test_a_scoped_listing_does_not_poison_the_full_one(library):
    client, files = _three_series(library)
    a, b = _patched(client)
    with a, b:
        list(lib.iter_library_videos(series_id=8))
        full = lib.library_videos()
    assert sorted(v for vs in full.values() for v in vs) == sorted(
        v for vs in files.values() for v in vs
    )
