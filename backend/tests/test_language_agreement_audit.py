"""Audit: do the German and English subtitle of one episode time-match? (Forgejo #78)

A subtitle saved for another episode keeps a plausible name and a plausible line
count, so only its times give it away: its lines fall where the other language's
lines are not. Two sidecars that disagree do not say which one is wrong, though
(real data 2026-12: 1 of 40 sampled findings was a fault of the flagged file), so a
pair is reported only when the video names the culprit: here its length, or the
same dialogue lying next to another episode. It reads only.
"""

from __future__ import annotations

import os
import random
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services import language_agreement_audit as audit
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
    audit.clear_embedded_cache()
    return tmp_path


def _past_the_end(seed: int, duration: float) -> list[float]:
    """Another episode's lines, the last ones starting after this video has ended."""
    return [t for t in _episode_times(seed) if t < duration] + [duration + 10, duration + 14]


@pytest.fixture
def culprit_en(library, monkeypatch):
    """S01E02: de fits the video; en is another episode and runs past the video's end."""
    german = _episode_times(5)
    duration = german[-1] + 1.0
    monkeypatch.setattr(audit, "_duration", lambda video: duration)
    return _episode(library, "Show - S01E02", {"de": german, "en": _past_the_end(6, duration)})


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
    assert audit.audit_language_agreement().unclear == 0


def test_a_pair_nobody_can_attribute_is_counted_and_not_reported(library):
    """Two episodes' files, no embedded track, both within the video: which one is wrong?"""
    _episode(library, "Show - S01E02", {"de": _episode_times(5), "en": _episode_times(6)})
    scan = audit.audit_language_agreement()
    assert scan.findings == []
    assert (scan.unclear, scan.videos) == (1, 1)


def test_the_file_that_runs_past_the_video_end_is_reported(library, culprit_en):
    (finding,) = scan_language_agreement()
    assert finding.video == culprit_en
    assert finding.culprit == finding.sidecar_a
    assert finding.culprit.endswith("Show - S01E02.en.srt")
    assert (finding.language_a, finding.language_b) == ("en", "de")
    assert finding.kind == "wrong_episode_or_content"
    assert finding.evidence == ("sidecars_disagree", "cues_past_video_end")
    assert finding.lift < 0.12
    assert finding.offset_s is None


def test_a_shifted_file_past_the_video_end_is_misaligned(library, monkeypatch):
    german = _episode_times(21)
    monkeypatch.setattr(audit, "_duration", lambda video: german[-1] + 1.0)
    _episode(library, "Show - S01E03", {"de": german, "en": [t + 6.0 for t in german]})
    (finding,) = scan_language_agreement()
    assert finding.kind == "misaligned"
    assert finding.language_a == "en"
    assert finding.offset_s == pytest.approx(6.0, abs=0.3)
    assert finding.evidence == ("sidecar_offset", "cues_past_video_end")


def test_the_copy_of_another_episodes_dialogue_is_the_culprit(library):
    """E01 and E02 hold the same .de; on E02 it disagrees with the English: E02's is the copy."""
    first = _episode_times(22)
    _episode(library, "Show - S01E01", {"de": first, "en": [t + 0.3 for t in first]})
    second = _episode(library, "Show - S01E02", {"de": first, "en": _episode_times(23)})
    (finding,) = scan_language_agreement()
    assert finding.video == second
    assert finding.culprit.endswith("Show - S01E02.de.srt")
    assert finding.evidence == ("sidecars_disagree", "same_dialogue_as_other_episode")
    assert finding.twin_of.endswith("Show - S01E01.mkv")


def test_copies_that_disagree_everywhere_name_nobody(library):
    first = _episode_times(24)
    _episode(library, "Show - S01E01", {"de": first, "en": _episode_times(25)})
    _episode(library, "Show - S01E02", {"de": first, "en": _episode_times(26)})
    scan = audit.audit_language_agreement()
    assert scan.findings == [] and scan.unclear == 2


def test_a_short_subtitle_is_not_judged(library):
    _episode(
        library, "Show - S01E03", {"de": _episode_times(7, n=20), "en": _episode_times(8, n=20)}
    )
    assert scan_language_agreement() == []


def test_a_single_language_has_nothing_to_compare(library):
    _episode(library, "Show - S01E04", {"de": _episode_times(9)})
    assert scan_language_agreement() == []


def test_requeue_trashes_the_culprit_only_and_searches_it_again(library, culprit_en):
    german, english = library / "Show - S01E02.de.srt", library / "Show - S01E02.en.srt"
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(culprit_en, "de")]) == 0  # the evidence does not name it
        requeue.assert_not_called()
        assert requeue_findings([(culprit_en, "en")]) == 1
    requeue.assert_called_once_with([(culprit_en, "en")])
    assert german.exists()
    assert not english.exists()
    assert any(".sublarr" in str(p) for p in library.rglob("Show - S01E02.en.srt"))


def test_requeue_ignores_a_pair_the_audit_does_not_report(library):
    video = _episode(library, "Show - S01E06", {"de": _episode_times(12), "en": _episode_times(13)})
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(video, "de")]) == 0
    requeue.assert_not_called()


def test_requeue_knows_the_copy_the_last_pass_named(library):
    """The twin lies next to another video: the re-check reads it from the last result."""
    from flask import current_app

    from services import audit_jobs

    first = _episode_times(27)
    _episode(library, "Show - S01E01", {"de": first, "en": [t + 0.3 for t in first]})
    second = _episode(library, "Show - S01E02", {"de": first, "en": _episode_times(28)})
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        audit_jobs.start(audit_jobs.language_agreement, current_app._get_current_object(), {})
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(second, "de")]) == 1
    requeue.assert_called_once_with([(second, "de")])


def test_the_routes(app_ctx, library, culprit_en):
    _episode(library, "Show - S01E09", {"de": _episode_times(13), "en": _episode_times(14)})
    client = app_ctx.test_client()
    url = "/api/v1/repair/language-agreement"
    before = client.get(url).get_json()
    assert before["scanned"] is False and before["findings"] == []
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert client.post(f"{url}/run", json={}).status_code == 202
    body = client.get(url).get_json()
    assert body["count"] == 1 and body["findings"][0]["video"] == culprit_en
    assert body["findings"][0]["culprit"].endswith(".en.srt")
    assert body["findings"][0]["evidence"] == ["sidecars_disagree", "cues_past_video_end"]
    assert (body["unclear"], body["pending"], body["videos"]) == (1, 0, 2)
    assert body["scanned"] is True and body["job"]["running"] is False
    assert body["job"]["done"] == body["job"]["total"] == 2
    item = {
        "video": culprit_en,
        "language": "en",
        "path": body["findings"][0]["culprit"],
        "mtime_ns": "1",
        "size": 10,
    }
    with patch("services.language_agreement_audit.requeue_findings", return_value=1) as requeue:
        resp = client.post(
            "/api/v1/repair/language-agreement/requeue",
            json={"items": [item]},
        )
    assert resp.status_code == 200 and resp.get_json()["requeued"] == 1
    requeue.assert_called_once_with([(culprit_en, "en")], exact={(culprit_en, "en"): item})
    # a pick that names no file, no time or no size is refused: the user saw one file
    for bad in ({"video": culprit_en, "language": "en"}, {**item, "size": None}):
        assert (
            client.post(
                "/api/v1/repair/language-agreement/requeue", json={"items": [bad]}
            ).status_code
            == 400
        )
    many = {"items": [item] * 201}
    assert client.post("/api/v1/repair/language-agreement/requeue", json=many).status_code == 400
    assert (
        client.post("/api/v1/repair/language-agreement/requeue", json={"items": "x"}).status_code
        == 400
    )


def test_requeue_re_checks_the_picked_videos_only(library, culprit_en):
    """Review 5 #9: no library scan inside the request — only the picked files are read."""
    other = _episode(library, "Show - S01E09", {"de": _episode_times(17), "en": _episode_times(18)})
    judged = []
    real = audit._evidence_for
    with (
        patch("services.suspect_sidecars.requeue_videos"),
        patch.object(audit, "audit_language_agreement", side_effect=AssertionError("full scan")),
        patch.object(
            audit,
            "_evidence_for",
            side_effect=lambda v, *a, **kw: judged.append(v) or real(v, *a, **kw),
        ),
    ):
        assert requeue_findings([(culprit_en, "en")]) == 1
    assert judged == [culprit_en] and other


def test_requeue_refuses_a_video_that_is_not_in_the_library(library, tmp_path_factory, monkeypatch):
    outside = tmp_path_factory.mktemp("outside")
    video = outside / "Stray - S01E01.mkv"
    video.write_bytes(b"x")
    german = _episode_times(19)
    monkeypatch.setattr(audit, "_duration", lambda video: german[-1] + 1.0)
    (outside / "Stray - S01E01.de.srt").write_bytes(_srt(german))
    (outside / "Stray - S01E01.en.srt").write_bytes(_srt(_past_the_end(20, german[-1] + 1.0)))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(str(video), "en")]) == 0
    requeue.assert_not_called()
    assert (outside / "Stray - S01E01.en.srt").exists()


def test_a_condemned_episode_is_no_reference_twin(library, monkeypatch):
    """E01 is itself in doubt (its .en runs past the end): its .de proves nothing for E02."""
    first = _episode_times(30)
    duration = first[-1] + 1.0
    monkeypatch.setattr(audit, "_duration", lambda video: duration)
    _episode(library, "Show - S01E01", {"de": first, "en": _past_the_end(31, duration)})
    inside = [t for t in _episode_times(32) if t < duration]
    _episode(library, "Show - S01E02", {"de": first, "en": inside})
    findings = scan_language_agreement()
    assert [f.video for f in findings if f.twin_of] == []


def test_a_twin_that_is_pending_is_no_reference(library, monkeypatch):
    first = _episode_times(33)
    _episode(library, "Show - S01E01", {"de": first, "en": [t + 0.3 for t in first]})
    second = _episode(library, "Show - S01E02", {"de": first, "en": _episode_times(34)})
    real = audit._evidence_for

    def judge(video, budget, twins=None, sidecars=None):
        if video.endswith("S01E01.mkv"):
            return audit._Judged(pending=True, sidecars=sidecars or [])
        return real(video, budget, twins, sidecars)

    monkeypatch.setattr(audit, "_evidence_for", judge)
    scan = audit.audit_language_agreement()
    assert [f for f in scan.findings if f.video == second] == []


def test_requeue_revalidates_the_twin(library):
    """The twin changed after the last pass: its copy no longer vouches for the culprit."""
    from flask import current_app

    from services import audit_jobs

    first = _episode_times(35)
    _episode(library, "Show - S01E01", {"de": first, "en": [t + 0.3 for t in first]})
    second = _episode(library, "Show - S01E02", {"de": first, "en": _episode_times(36)})
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        audit_jobs.start(audit_jobs.language_agreement, current_app._get_current_object(), {})
    # E01's English is replaced by another episode: E01 is now in doubt itself.
    (library / "Show - S01E01.en.srt").write_bytes(_srt(_episode_times(37)))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(second, "de")]) == 0
    requeue.assert_not_called()


def _exact(finding):
    return {
        "video": finding.video,
        "language": finding.language_a,
        "path": finding.culprit,
        "mtime_ns": finding.culprit_mtime_ns,
        "size": finding.culprit_size,
    }


def test_a_finding_carries_the_file_token(library, culprit_en):
    (finding,) = scan_language_agreement()
    stat = os.stat(finding.culprit)
    assert (finding.culprit_mtime_ns, finding.culprit_size) == (str(stat.st_mtime_ns), stat.st_size)


def test_requeue_with_a_path_acts_on_that_exact_file(library, culprit_en):
    (finding,) = scan_language_agreement()
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert (
            requeue_findings([(culprit_en, "en")], exact={(culprit_en, "en"): _exact(finding)}) == 1
        )
    requeue.assert_called_once_with([(culprit_en, "en")])
    assert not (library / "Show - S01E02.en.srt").exists()


def test_requeue_skips_a_file_that_changed_since_the_scan(library, culprit_en):
    (finding,) = scan_language_agreement()
    exact = _exact(finding)
    (library / "Show - S01E02.en.srt").write_bytes(_srt(_past_the_end(6, 1e9)) + b"\n")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(culprit_en, "en")], exact={(culprit_en, "en"): exact}) == 0
    requeue.assert_not_called()
    assert (library / "Show - S01E02.en.srt").exists()


def test_requeue_skips_when_another_sidecar_is_now_the_culprit(library, culprit_en):
    """A bigger .en.ass appeared: the language now resolves to another file than the finding's."""
    (finding,) = scan_language_agreement()
    exact = _exact(finding) | {"path": str(library / "Show - S01E02.en.other.srt")}
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([(culprit_en, "en")], exact={(culprit_en, "en"): exact}) == 0
    requeue.assert_not_called()
    assert (library / "Show - S01E02.en.srt").exists()


def test_the_route_passes_the_exact_path_on(app_ctx, library, culprit_en):
    client = app_ctx.test_client()
    item = {"video": culprit_en, "language": "en", "path": "/x.en.srt", "mtime_ns": 5, "size": 9}
    with patch("services.language_agreement_audit.requeue_findings", return_value=1) as requeue:
        resp = client.post("/api/v1/repair/language-agreement/requeue", json={"items": [item]})
    assert resp.status_code == 200
    requeue.assert_called_once_with([(culprit_en, "en")], exact={(culprit_en, "en"): item})
    bad = {"video": culprit_en, "language": "en", "path": 5}
    assert (
        client.post("/api/v1/repair/language-agreement/requeue", json={"items": [bad]}).status_code
        == 400
    )


def test_requeue_checks_the_bytes_even_when_new_file_still_has_the_same_fault(
    app_ctx, library, culprit_en
):
    """The replacement still runs past the end. The user only selected the first file."""
    import hashlib

    (finding,) = scan_language_agreement()
    path = library / "Show - S01E02.en.srt"
    before = path.read_bytes()
    stat = path.stat()
    item = _exact(finding) | {"sha256": hashlib.sha256(before).hexdigest()}
    path.write_bytes(before.replace(b"Line number", b"Next number"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        resp = app_ctx.test_client().post(
            "/api/v1/repair/language-agreement/requeue", json={"items": [item]}
        )
    assert resp.get_json() == {"requeued": 0}
    assert finding.as_dict()["culprit_sha256"] == item["sha256"]
    assert path.is_file()
    requeue.assert_not_called()


def test_requeue_rejects_bad_content_token(app_ctx, library, culprit_en):
    (finding,) = scan_language_agreement()
    item = _exact(finding) | {"sha256": ""}
    with patch("services.suspect_sidecars.requeue_videos"):
        resp = app_ctx.test_client().post(
            "/api/v1/repair/language-agreement/requeue", json={"items": [item]}
        )
    assert resp.status_code == 400
    assert (library / "Show - S01E02.en.srt").is_file()


def test_legacy_requeue_uses_last_scan_digest_when_available(app_ctx, library, culprit_en):
    client = app_ctx.test_client()
    url = "/api/v1/repair/language-agreement"
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert client.post(f"{url}/run", json={}).status_code == 202
    (finding,) = scan_language_agreement()
    path = library / "Show - S01E02.en.srt"
    st = path.stat()
    path.write_bytes(path.read_bytes().replace(b"Line number", b"Next number"))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with patch("services.suspect_sidecars.requeue_videos"):
        response = client.post(f"{url}/requeue", json={"items": [_exact(finding)]})
    assert response.get_json() == {"requeued": 0}
    assert path.is_file()
