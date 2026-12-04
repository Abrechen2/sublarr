"""Audit: does a sidecar time-match an embedded track of another language?

Real case: E01 held a ``.de.ass`` while its embedded English track belonged to the
episode. When a video has a sidecar in language L and a text track in a different
language M and no sidecar in M, the track's dialogue is extracted to a temp file and
compared with the same lift-vs-chance metric. Requeue only ever acts on the sidecar.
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

    def list(self, video):
        return self.streams

    def extract(self, video, sub_index, codec):
        self.extracted.append(sub_index)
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
    assert finding.sidecar_a.endswith("Show - S01E01.de.srt")
    assert finding.lift < 0.15


def test_sidecar_pairs_say_the_other_side_is_a_sidecar(library):
    _video(library, "Show - S01E02", {"de": _times(4), "en": _times(5)})
    with _Tracks([], {}):
        (finding,) = audit.scan_language_agreement()
    assert finding.source_b == "sidecar"
    assert finding.stream_b is None


def test_a_track_in_a_language_with_a_sidecar_is_not_extracted(library):
    _video(library, "Show - S01E03", {"de": _times(6), "en": _times(6)})
    with _Tracks([_stream(0, "eng")], {0: _times(7)}) as tracks:
        assert audit.scan_language_agreement() == []
    assert tracks.extracted == []


def test_a_track_in_the_sidecars_own_language_is_not_extracted(library):
    _video(library, "Show - S01E04", {"de": _times(8)})
    with _Tracks([_stream(0, "ger")], {0: _times(9)}) as tracks:
        assert audit.scan_language_agreement() == []
    assert tracks.extracted == []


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
        first = audit.scan_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 1
        assert len(first) == 1
        second = audit.scan_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 2  # the first video came from the cache
        assert len(second) == 2
        audit.scan_language_agreement(max_extracts=1)
        assert len(tracks.extracted) == 2


def test_requeue_trashes_only_the_sidecar_never_the_embedded_side(library):
    video = _video(library, "Show - S01E08", {"de": _times(14)})
    sidecar = library / "Show - S01E08.de.srt"
    with _Tracks([_stream(0, "eng")], {0: _times(15)}):
        with patch("services.suspect_sidecars.requeue_videos") as requeue:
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
        assert audit.scan_language_agreement() == []
