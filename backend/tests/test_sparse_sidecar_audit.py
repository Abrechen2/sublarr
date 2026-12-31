"""Library-wide audit of sparse and truncated full-subtitle sidecars (issue #86).

Prod 2026-12-04: 436 sidecars held 1-3 events instead of hundreds, or ended
before half of the video. The audit finds them for the languages an item
targets, never flags a karaoke-heavy fansub ASS whose dialogue counter reads
zero, and requeues without deleting anything.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services.sparse_sidecar_audit import (
    requeue_findings,
    scan_sparse_sidecars,
)

_DURATION = 24 * 60.0


def _ts(seconds: float) -> str:
    ms = int(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt(count: int, *, step: float = 5.0) -> bytes:
    blocks = []
    for i in range(count):
        start = 10 + i * step
        blocks.append(f"{i + 1}\n{_ts(start)} --> {_ts(start + 2)}\nLine number {i} of talk\n")
    return "\n".join(blocks).encode()


def _ass(count: int, style: str) -> bytes:
    head = (
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: {style},Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,"
        "100,100,0,0,1,2,2,2,10,10,10,1\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    rows = []
    for i in range(count):
        start = 5 + i * 0.5
        s = f"0:{int(start // 60):02d}:{start % 60:05.2f}"
        e = f"0:{int((start + 0.4) // 60):02d}:{(start + 0.4) % 60:05.2f}"
        rows.append(f"Dialogue: 0,{s},{e},{style},,0,0,0,,{{\\k20}}la{{\\k20}}la {i}")
    return (head + "\n".join(rows) + "\n").encode()


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    monkeypatch.setattr("subtitle_plausibility.video_duration_s", lambda path: _DURATION)
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    return tmp_path


def _episode(folder, name, language="de", *, sidecar: bytes | None, fmt="srt"):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    if sidecar is not None:
        (folder / f"{name}.{language}.{fmt}").write_bytes(sidecar)
    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type="episode",
            title=name,
            file_path=str(video),
            target_language=language,
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()
    return str(video)


def test_a_full_subtitle_is_not_a_finding(library):
    _episode(library, "Show - S01E01", sidecar=_srt(300))
    assert scan_sparse_sidecars() == []


def test_a_three_line_sidecar_is_sparse(library):
    video = _episode(library, "Show - S01E02", sidecar=_srt(3))
    (finding,) = scan_sparse_sidecars()
    assert finding.video == video
    assert finding.language == "de"
    assert finding.verdict == "sparse"
    assert finding.total_events == 3


def test_a_sidecar_that_ends_before_half_of_the_video_is_truncated(library):
    # 120 lines look like talk, but all of them lie in the first 12.5 minutes.
    _episode(library, "Show - S01E03", sidecar=_srt(120, step=5.0))
    (finding,) = scan_sparse_sidecars()
    assert finding.verdict == "truncated"
    assert finding.last_event_s < _DURATION / 2


def test_karaoke_ass_with_a_zero_dialogue_count_is_unclear_not_sparse(library):
    _episode(library, "Show - S01E04", sidecar=_ass(400, "OP"), fmt="ass")
    findings = scan_sparse_sidecars()
    assert [f.verdict for f in findings] in ([], ["unclear"])
    assert all(f.verdict != "sparse" for f in findings)


def test_a_language_the_item_does_not_target_is_left_alone(library):
    video = _episode(library, "Show - S01E05", sidecar=_srt(300))
    # a stray English 2-liner next to a full German subtitle
    (library / "Show - S01E05.en.srt").write_bytes(_srt(2))
    assert video and scan_sparse_sidecars() == []


def test_a_missing_sidecar_is_not_a_finding(library):
    _episode(library, "Show - S01E06", sidecar=None)
    assert scan_sparse_sidecars() == []


def test_the_language_filter_restricts_the_scan(library):
    _episode(library, "Show - S01E07", "de", sidecar=_srt(3))
    _episode(library, "Show - S01E08", "en", sidecar=_srt(3))
    assert {f.language for f in scan_sparse_sidecars()} == {"de", "en"}
    assert {f.language for f in scan_sparse_sidecars(language="en")} == {"en"}


def test_requeue_moves_the_file_to_the_restorable_trash_and_searches_again(library):
    """It must not depend on auto-repair: a sparse file that stays is still 'present'."""
    video = _episode(library, "Show - S01E09", sidecar=_srt(3))
    sidecar = library / "Show - S01E09.de.srt"
    findings = scan_sparse_sidecars()
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings(findings) == 1
    requeue.assert_called_once_with([(video, "de")])
    assert not sidecar.exists()
    assert any(".sublarr" in str(p) for p in library.rglob("Show - S01E09.de.srt"))


def test_requeue_skips_unclear_findings(library):
    _episode(library, "Show - S01E10", sidecar=_ass(400, "OP"), fmt="ass")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings(scan_sparse_sidecars()) == 0
    requeue.assert_not_called()


def _ass_sparse(count: int) -> bytes:
    return _ass(count, "Default").replace(b"{\\k20}la{\\k20}la", b"Word")


def test_every_format_of_the_language_goes_to_the_trash(library):
    """Review 5 #10: a sparse .de.ass left behind still counts as the German subtitle."""
    video = _episode(library, "Show - S01E12", sidecar=_srt(3))
    (library / "Show - S01E12.de.ass").write_bytes(_ass_sparse(3))
    (finding,) = scan_sparse_sidecars()
    assert sorted(os.path.basename(p) for p in (finding.sidecar, *finding.other_sidecars)) == [
        "Show - S01E12.de.ass",
        "Show - S01E12.de.srt",
    ]
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings([finding]) == 1
    requeue.assert_called_once_with([(video, "de")])
    assert not (library / "Show - S01E12.de.srt").exists()
    assert not (library / "Show - S01E12.de.ass").exists()


def test_an_unclear_format_next_to_a_sparse_one_keeps_both(library):
    _episode(library, "Show - S01E13", sidecar=_srt(3))
    (library / "Show - S01E13.de.ass").write_bytes(_ass(400, "OP"))
    (finding,) = scan_sparse_sidecars()
    assert finding.verdict == "unclear"
    with patch("services.suspect_sidecars.requeue_videos"):
        assert requeue_findings([finding]) == 0
    assert (library / "Show - S01E13.de.srt").exists()


def _wait_for_requeue():
    from routes import repair

    assert repair._sparse_requeue_lock.acquire(timeout=10)
    repair._sparse_requeue_lock.release()


def test_the_routes_list_and_requeue(app_ctx, library):
    client = app_ctx.test_client()
    _episode(library, "Show - S01E11", sidecar=_srt(3))
    _episode(library, "Show - S01E14", sidecar=_srt(3))
    listing = client.get("/api/v1/repair/sparse-sidecars").get_json()
    assert listing["count"] == 2
    assert listing["findings"][0]["verdict"] == "sparse"
    picked = str(library / "Show - S01E14.de.srt")
    with patch("services.suspect_sidecars.requeue_videos"):
        resp = client.post("/api/v1/repair/sparse-sidecars/requeue", json={"paths": [picked]})
        _wait_for_requeue()
    assert resp.status_code == 202 and resp.get_json()["count"] == 1
    assert not os.path.exists(picked)
    assert (library / "Show - S01E11.de.srt").exists()


def test_requeue_without_a_selection_or_a_confirmed_count_is_refused(app_ctx, library):
    """Review 5 #10: no bulk trash of every finding on a bare POST."""
    client = app_ctx.test_client()
    _episode(library, "Show - S01E15", sidecar=_srt(3))
    url = "/api/v1/repair/sparse-sidecars/requeue"
    assert client.post(url, json={}).status_code == 400
    assert client.post(url, json={"paths": "x"}).status_code == 400
    stale = client.post(url, json={"confirm_count": 5})
    assert stale.status_code == 409 and stale.get_json()["count"] == 1
    assert (library / "Show - S01E15.de.srt").exists()
    with patch("services.suspect_sidecars.requeue_videos"):
        ok = client.post(url, json={"confirm_count": 1})
        _wait_for_requeue()
    assert ok.status_code == 202
    assert not (library / "Show - S01E15.de.srt").exists()


def test_requeue_preserves_replacement_between_scan_and_trash(library):
    _episode(library, "Show - S01E15", sidecar=_srt(3))
    findings = scan_sparse_sidecars()
    assert findings
    path = library / "Show - S01E15.de.srt"
    st = path.stat()
    replacement = path.read_bytes().replace(b"1", b"2")
    path.write_bytes(replacement)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert requeue_findings(findings) == 0
    requeue.assert_not_called()
    assert path.read_bytes() == replacement


def test_complete_language_variant_prevents_sparse_requeue(library):
    _episode(library, "Show - S01E17", sidecar=_srt(3))
    (library / "Show - S01E17.GER.SDH.SRT").write_bytes(_srt(240))
    assert scan_sparse_sidecars() == []
