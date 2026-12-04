"""Audit: do the German and English subtitle of one episode time-match? (Forgejo #78)

A subtitle saved for another episode keeps a plausible name and a plausible line
count, so only its times give it away: its lines fall where the other language's
lines are not. The audit compares the dialogue start times of every language pair of
a video and lists the pairs that do not agree. It reads only.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services.language_agreement_audit import agreement, requeue_findings, scan_language_agreement


def _ts(seconds: float) -> str:
    ms = int(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt(starts: list[float]) -> bytes:
    blocks = [
        f"{i + 1}\n{_ts(t)} --> {_ts(t + 2)}\nLine number {i} of talk\n"
        for i, t in enumerate(starts)
    ]
    return "\n".join(blocks).encode()


def _episode_times(seed: int, n: int = 200) -> list[float]:
    rng = random.Random(seed)
    t, out = 5.0, []
    for _ in range(n):
        t += rng.uniform(2.5, 9.0)
        out.append(round(t, 2))
    return out


def test_the_same_episode_agrees():
    times = _episode_times(1)
    jittered = [t + random.Random(i).uniform(-0.4, 0.4) for i, t in enumerate(times)]
    assert agreement(times, jittered) > 0.5


def test_another_episode_does_not():
    assert agreement(_episode_times(1), _episode_times(2)) < 0.15


def test_a_constant_shift_is_visible_as_an_offset():
    times = _episode_times(3)
    shifted = [t + 6.0 for t in times]
    result = agreement(times, shifted, with_offset=True)
    assert result.lift < 0.15
    assert result.offset_s == pytest.approx(6.0, abs=0.5)


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    return tmp_path


def _episode(folder, name, languages: dict[str, list[float]]):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    for lang, starts in languages.items():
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


def test_a_matching_pair_is_not_reported(library):
    times = _episode_times(4)
    _episode(library, "Show - S01E01", {"de": times, "en": [t + 0.2 for t in times]})
    assert scan_language_agreement() == []


def test_a_pair_from_two_episodes_is_reported(library):
    video = _episode(library, "Show - S01E02", {"de": _episode_times(5), "en": _episode_times(6)})
    (finding,) = scan_language_agreement()
    assert finding.video == video
    assert {finding.language_a, finding.language_b} == {"de", "en"}
    assert finding.lift < 0.15
    assert finding.offset_s is None


def test_a_short_subtitle_is_not_judged(library):
    _episode(
        library, "Show - S01E03", {"de": _episode_times(7, n=20), "en": _episode_times(8, n=20)}
    )
    assert scan_language_agreement() == []


def test_a_single_language_has_nothing_to_compare(library):
    _episode(library, "Show - S01E04", {"de": _episode_times(9)})
    assert scan_language_agreement() == []


def test_requeue_trashes_the_chosen_language_only_and_searches_it_again(library):
    video = _episode(library, "Show - S01E05", {"de": _episode_times(10), "en": _episode_times(11)})
    german, english = library / "Show - S01E05.de.srt", library / "Show - S01E05.en.srt"
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(video, "de")]) == 1
    requeue.assert_called_once_with([(video, "de")])
    assert not german.exists()
    assert english.exists()
    assert any(".sublarr" in str(p) for p in library.rglob("Show - S01E05.de.srt"))


def test_requeue_ignores_a_pair_the_audit_does_not_report(library):
    times = _episode_times(12)
    video = _episode(library, "Show - S01E06", {"de": times, "en": times})
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(video, "de")]) == 0
    requeue.assert_not_called()


def test_the_routes(app_ctx, library):
    video = _episode(library, "Show - S01E07", {"de": _episode_times(13), "en": _episode_times(14)})
    client = app_ctx.test_client()
    url = "/api/v1/repair/language-agreement"
    before = client.get(url).get_json()
    assert before["scanned"] is False and before["findings"] == []
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert client.post(f"{url}/run", json={}).status_code == 202
    body = client.get(url).get_json()
    assert body["count"] == 1 and body["findings"][0]["video"] == video
    assert body["scanned"] is True and body["job"]["running"] is False
    assert body["job"]["done"] == body["job"]["total"] == 1
    with patch("services.language_agreement_audit.requeue_findings", return_value=1) as requeue:
        resp = client.post(
            "/api/v1/repair/language-agreement/requeue",
            json={"items": [{"video": video, "language": "de"}]},
        )
    assert resp.status_code == 200 and resp.get_json()["requeued"] == 1
    requeue.assert_called_once_with([(video, "de")])
    assert (
        client.post("/api/v1/repair/language-agreement/requeue", json={"items": "x"}).status_code
        == 400
    )


def test_requeue_re_checks_the_picked_videos_only(library):
    """Review 5 #9: no library scan inside the request — only the picked files are read."""
    import services.language_agreement_audit as audit

    video = _episode(library, "Show - S01E08", {"de": _episode_times(15), "en": _episode_times(16)})
    other = _episode(library, "Show - S01E09", {"de": _episode_times(17), "en": _episode_times(18)})
    judged = []
    real = audit._findings_for
    with (
        patch("services.suspect_sidecars.requeue_videos"),
        patch.object(audit, "scan_language_agreement", side_effect=AssertionError("full scan")),
        patch.object(
            audit, "_findings_for", side_effect=lambda v, b=None: judged.append(v) or real(v, b)
        ),
    ):
        assert requeue_findings([(video, "de")]) == 1
    assert judged == [video] and other


def test_requeue_refuses_a_video_that_is_not_in_the_library(library, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    video = outside / "Stray - S01E01.mkv"
    video.write_bytes(b"x")
    for lang, seed in (("de", 19), ("en", 20)):
        (outside / f"Stray - S01E01.{lang}.srt").write_bytes(_srt(_episode_times(seed)))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(str(video), "de")]) == 0
    requeue.assert_not_called()
    assert (outside / "Stray - S01E01.de.srt").exists()
