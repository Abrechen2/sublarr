"""Audit: does a sidecar time-match the embedded text tracks of its video?

Real case: E01 held a ``.de.ass`` while its embedded English track belonged to the
episode. An embedded track is the video's own witness, whatever its language: a
sidecar that matches none of them at any offset is not this video's dialogue, one
that matches a track (also the one in its own language) is vouched for. The tracks
are extracted to a temp file, never into the library. Requeue only ever acts on the
sidecar.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services import language_agreement_audit as audit


def _ts(seconds: float) -> str:
    ms = int(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt(starts: list[float]) -> bytes:
    blocks = [
        f"{i + 1}\n{_ts(t)} --> {_ts(t + 2)}\nLine number {i} of talk\n"
        for i, t in enumerate(starts)
    ]
    return "\n".join(blocks).encode()


def _times(seed: int, n: int = 200) -> list[float]:
    rng = random.Random(seed)
    t, out = 5.0, []
    for _ in range(n):
        t += rng.uniform(2.5, 9.0)
        out.append(round(t, 2))
    return out


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    audit.clear_embedded_cache()
    return tmp_path


def _video(folder, name, sidecars: dict[str, list[float]]):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    for lang, starts in sidecars.items():
        (folder / f"{name}.{lang}.srt").write_bytes(_srt(starts))
    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type="episode",
            title=name,
            file_path=str(video),
            target_language="de",
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()
    return str(video)


def _stream(index: int, lang: str, codec: str = "subrip", forced: bool = False) -> dict:
    return {
        "sub_index": index,
        "codec": codec,
        "lang": lang,
        "title": "",
        "forced": forced,
        "default": False,
    }


class _Tracks:
    """Stands in for ffprobe and ffmpeg: ``{video: {sub_index: starts}}``."""

    def __init__(self, streams: list[dict], starts: dict[int, list[float]]):
        self.streams = streams
        self.starts = starts
        self.extracted: list[int] = []
        self.videos: list[str] = []

    def list(self, video):
        return self.streams

    def extract(self, video, sub_index, codec):
        self.extracted.append(sub_index)
        self.videos.append(video)
        return _srt(self.starts[sub_index])

    def __enter__(self):
        self._patches = [
            patch("services.subtitle_health.raw_io.list_subtitle_streams", self.list),
            patch("services.subtitle_health.raw_io.extract_track_raw", self.extract),
        ]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()


def test_a_sidecar_that_matches_the_embedded_track_is_fine(library):
    times = _times(1)
    _video(library, "Show - S01E01", {"de": times})
    with _Tracks([_stream(0, "eng")], {0: [t + 0.2 for t in times]}):
        assert audit.scan_language_agreement() == []


def test_a_sidecar_from_another_episode_is_reported_against_the_embedded_track(library):
    video = _video(library, "Show - S01E01", {"de": _times(2)})
    with _Tracks([_stream(0, "eng")], {0: _times(3)}):
        (finding,) = audit.scan_language_agreement()
    assert finding.video == video
    assert (finding.language_a, finding.language_b) == ("de", "en")
    assert finding.source_b == "embedded"
    assert finding.stream_b == 0
    assert finding.sidecar_b == ""
    assert finding.culprit == finding.sidecar_a
    assert finding.sidecar_a.endswith("Show - S01E01.de.srt")
    assert finding.kind == "wrong_episode_or_content"
    assert finding.evidence == ("embedded_disagrees",)
    assert finding.lift < 0.12


def test_the_embedded_track_decides_between_two_sidecars(library):
    """de is the episode the track speaks, en is not: en is named, de is not."""
    times = _times(4)
    _video(library, "Show - S01E02", {"de": [t + 0.3 for t in times], "en": _times(5)})
    with _Tracks([_stream(0, "jpn")], {0: times}):
        (finding,) = audit.scan_language_agreement()
    assert (finding.language_a, finding.language_b) == ("en", "ja")
    assert finding.source_b == "embedded"


def test_a_track_in_the_sidecars_own_language_vouches_for_it(library):
    """Sample #12: the de sidecar is the embedded de track, the en sidecar is 6 s late."""
    times = _times(6)
    _video(library, "Show - S01E03", {"de": times, "en": [t + 6.0 for t in times]})
    with _Tracks([_stream(0, "ger")], {0: times}) as tracks:
        (finding,) = audit.scan_language_agreement()
    assert tracks.extracted == [0]
    assert (finding.language_a, finding.kind) == ("en", "misaligned")
    assert finding.offset_s == pytest.approx(6.0, abs=0.3)
    assert finding.evidence == ("embedded_offset",)


def test_a_sidecar_that_fits_neither_track_says_so(library):
    episode = _times(8)
    _video(library, "Show - S01E04", {"de": _times(9)})
    streams = [_stream(0, "eng"), _stream(1, "ger")]
    with _Tracks(streams, {0: episode, 1: [t + 0.2 for t in episode]}):
        (finding,) = audit.scan_language_agreement()
    assert finding.evidence == ("embedded_disagrees", "embedded_own_language_disagrees")
    assert finding.language_b == "en"


def test_image_and_forced_tracks_are_skipped(library):
    _video(library, "Show - S01E05", {"de": _times(10)})
    streams = [_stream(0, "eng", codec="hdmv_pgs_subtitle"), _stream(1, "jpn", forced=True)]
    with _Tracks(streams, {}) as tracks:
        assert audit.scan_language_agreement() == []
    assert tracks.extracted == []


def test_extraction_is_capped_per_request_and_cached_by_mtime(library):
    _video(library, "Show - S01E06", {"de": _times(11)})
    _video(library, "Show - S01E07", {"de": _times(12)})
    with _Tracks([_stream(0, "eng")], {0: _times(13)}) as tracks:
        first = audit.audit_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 1
        assert (len(first.findings), first.pending) == (1, 1)  # the other one is not judged yet
        second = audit.audit_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 2  # the first video came from the cache
        assert (len(second.findings), second.pending) == (2, 0)
        audit.scan_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 2


def test_videos_whose_sidecars_disagree_are_read_first(library):
    """The budget goes to the open questions before it goes through the alphabet."""
    _video(library, "Show - S01E01", {"de": _times(20)})
    disputed = _video(library, "Show - S01E02", {"de": _times(21), "en": _times(22)})
    with _Tracks([_stream(0, "jpn")], {0: _times(21)}) as tracks:
        scan = audit.audit_language_agreement(max_extracts=1)
    assert tracks.videos == [disputed]
    assert [f.language_a for f in scan.findings] == ["en"]
    assert scan.pending == 1


def test_the_extracted_tracks_survive_a_restart(library, monkeypatch):
    """Real data: about ten seconds per track on a NAS — a restart must not start over."""
    from config import get_settings
    from services import agreement_tracks

    monkeypatch.setattr(get_settings(), "config_dir", str(library / "cfg"), raising=False)
    _video(library, "Show - S01E01", {"de": _times(23)})
    with _Tracks([_stream(0, "eng")], {0: _times(24)}) as tracks:
        assert len(audit.scan_language_agreement()) == 1
        assert (library / "cfg" / "cache" / agreement_tracks.CACHE_FILE).is_file()
        # a new process: nothing in memory
        audit.clear_embedded_cache()
        monkeypatch.setattr(agreement_tracks, "_cache_loaded", False)
        assert len(audit.scan_language_agreement()) == 1
    assert tracks.extracted == [0]


def test_requeue_trashes_only_the_sidecar_never_the_embedded_side(library):
    video = _video(library, "Show - S01E08", {"de": _times(14)})
    sidecar = library / "Show - S01E08.de.srt"
    with (
        _Tracks([_stream(0, "eng")], {0: _times(15)}),
        patch("services.suspect_sidecars.requeue_videos") as requeue,
    ):
        assert audit.requeue_findings([(video, "en")]) == 0
        requeue.assert_not_called()
        assert sidecar.exists()
        assert audit.requeue_findings([(video, "de")]) == 1
    requeue.assert_called_once_with([(video, "de")])
    assert not sidecar.exists()


def test_a_failing_probe_does_not_stop_the_audit(library):
    _video(library, "Show - S01E09", {"de": _times(16)})

    def boom(video):
        raise RuntimeError("ffprobe failed")

    with patch("services.subtitle_health.raw_io.list_subtitle_streams", boom):
        scan = audit.audit_language_agreement()
    assert scan.findings == []
    assert (scan.videos, scan.pending) == (1, 0)  # judged without a track, not skipped


def test_the_job_takes_the_extraction_budget(app_ctx, library):
    _video(library, "Show - S01E10", {"de": _times(30)})
    client = app_ctx.test_client()
    url = "/api/v1/repair/language-agreement"
    with (
        _Tracks([_stream(0, "eng")], {0: _times(31)}) as tracks,
        patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()),
    ):
        assert client.post(f"{url}/run", json={"max_extracts": 0}).status_code == 202
        body = client.get(url).get_json()
        assert (body["count"], body["pending"], tracks.extracted) == (0, 1, [])
        assert client.post(f"{url}/run", json={"max_extracts": "many"}).status_code == 400
        assert client.post(f"{url}/run", json={}).status_code == 202
        body = client.get(url).get_json()
    assert (body["count"], body["pending"]) == (1, 0)
    assert body["params"]["max_extracts"] is None


@pytest.mark.parametrize("title", ["Signs & Songs", "Signs", "Songs", "Forced"])
def test_a_signs_or_songs_track_by_title_is_no_witness(library, title):
    times = _times(7)
    _video(library, "Show - S01E01", {"de": times})
    track = _stream(0, "eng") | {"title": title}
    with _Tracks([track], {0: _times(8)}):
        assert audit.scan_language_agreement() == []
