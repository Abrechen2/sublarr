"""Audit: two episodes of one series never share their dialogue (prod 2026-12).

'Can a Boy-Girl Friendship Survive' S01E01 and S01E02 each held a .de.ass with 416
Dialogue lines at identical times and with identical text. The file hashes differed
only in the header. The audit fingerprints the normalised dialogue of every sidecar
and groups identical fingerprints across different videos of one series.
"""

from __future__ import annotations

import json
import os
import random
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from db.models.providers import SubtitleDownload
from extensions import db
from services import duplicate_dialogue_audit as audit


def _ass_time(seconds: float) -> str:
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass(seed: int, n: int = 60, header: str = "Original") -> bytes:
    rng = random.Random(seed)
    lines = [
        "[Script Info]",
        f"Title: {header}",
        "ScriptType: v4.00+",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour,"
        " BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle,"
        " BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    t = 5.0
    for i in range(n):
        t += rng.uniform(2.5, 9.0)
        text = f"{{\\an8\\i1}}Sentence {seed}-{i} said aloud"
        lines.append(f"Dialogue: 0,{_ass_time(t)},{_ass_time(t + 2)},Default,,0,0,0,,{text}")
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    audit.clear_cache()
    return tmp_path


def _episode(folder, name, subs: dict[str, bytes], *, series=1, instance="", item="episode"):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    for tag, content in subs.items():
        (folder / f"{name}.{tag}").write_bytes(content)
    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type=item,
            title=name,
            sonarr_series_id=series,
            file_path=str(video),
            target_language="de",
            instance_name=instance,
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()
    return str(video)


def _download(video: str, language: str, release: str, source: str = "provider"):
    db.session.add(
        SubtitleDownload(
            provider_name="animetosho",
            subtitle_id="1",
            language=language,
            format="ass",
            file_path=video,
            source=source,
            downloaded_at=datetime.now(UTC),
            decision_log_json=json.dumps({"final": {"filename": release, "release_info": release}}),
        )
    )
    db.session.commit()


def test_identical_dialogue_in_two_episodes_is_one_group(library):
    shared = _ass(1)
    e1 = _episode(library, "Show - S01E01", {"de.ass": shared})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(1, header="Other header")})
    result = audit.scan_duplicate_dialogue()
    (group,) = result.groups
    assert {m.video for m in group.members} == {e1, e2}
    assert group.language == "de"
    assert group.format == "ass"
    assert group.dialogue_lines == 60


def test_different_dialogue_is_not_reported(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(1)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(2)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_override_tags_and_timing_noise_below_a_tenth_do_not_matter(library):
    plain = _ass(3).decode().replace("{\\an8\\i1}", "").encode()
    _episode(library, "Show - S01E01", {"de.ass": _ass(3)})
    _episode(library, "Show - S01E02", {"de.ass": plain})
    assert len(audit.scan_duplicate_dialogue().groups) == 1


def test_a_short_file_is_ignored(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(4, n=10)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(4, n=10)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_other_series_other_language_other_format_are_not_grouped(library):
    _episode(library, "A - S01E01", {"de.ass": _ass(5), "en.ass": _ass(5)}, series=1)
    _episode(library, "B - S01E01", {"de.ass": _ass(5)}, series=2)
    assert audit.scan_duplicate_dialogue().groups == []


def test_the_same_episode_twice_is_no_duplicate(library):
    _episode(library, "Show - S01E01 - v1", {"de.ass": _ass(6)})
    _episode(library, "Show - S01E01 - v2", {"de.ass": _ass(6)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_two_instances_with_the_same_series_id_are_not_grouped(library):
    two = [
        {"name": "Sonarr 1", "url": "http://s1:8989", "api_key": "k"},
        {"name": "Sonarr 4K", "url": "http://s2:8989", "api_key": "k"},
    ]
    _episode(library, "Show - S01E01", {"de.ass": _ass(7)}, instance="Sonarr 1")
    _episode(library, "Show - S01E02", {"de.ass": _ass(7)}, instance="Sonarr 4K")
    with patch("config.get_sonarr_instances", return_value=two):
        assert audit.scan_duplicate_dialogue().groups == []
        assert audit.scan_duplicate_dialogue(instance="Sonarr 4K").groups == []


def test_the_release_that_names_the_episode_is_kept(library):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(8)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(8)})
    _download(e1, "de", "[Grp] Show - S01E01 [1080p]")
    _download(e2, "de", "[Grp] Show - S01E01 [1080p]")
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided is False
    assert [m.video for m in group.members if m.flagged] == [e2]
    by_video = {m.video: m.provenance for m in group.members}
    assert by_video == {e1: "match", e2: "mismatch"}


def test_without_provenance_the_group_is_undecided(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(9)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(9)})
    old = datetime.now().timestamp() - 1000
    os.utime(library / "Show - S01E01.de.ass", (old, old))
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided is True
    assert [m.video for m in group.members if m.flagged] == [e2]  # the later-written one


def test_each_sidecar_is_read_once_and_cached_by_mtime_and_size(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(10)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(10)})
    first = audit.scan_duplicate_dialogue()
    assert first.files_read == 2
    second = audit.scan_duplicate_dialogue()
    assert second.files_read == 0
    assert len(second.groups) == 1
    path = library / "Show - S01E02.de.ass"
    path.write_bytes(_ass(11))
    third = audit.scan_duplicate_dialogue()
    assert third.files_read == 1
    assert third.groups == []


def test_the_scan_stops_at_the_file_cap_and_says_so(library):
    for i in range(1, 5):
        _episode(library, f"Show - S01E0{i}", {"de.ass": _ass(12)})
    capped = audit.scan_duplicate_dialogue(max_files=2)
    assert capped.files_read == 2
    assert capped.capped is True
    full = audit.scan_duplicate_dialogue(max_files=2)  # the rest comes from the next pass
    assert full.capped is False
    assert len(full.groups[0].members) == 4


def test_requeue_trashes_the_chosen_paths_only_and_searches_again(library):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(13)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(13)})
    chosen = str(library / "Show - S01E01.de.ass")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_paths([chosen]) == 1
    requeue.assert_called_once_with([(e1, "de")])
    assert not os.path.exists(chosen)
    assert os.path.exists(library / "Show - S01E02.de.ass")
    assert any(".sublarr_trash" in str(p) for p in library.rglob("Show - S01E01.de.ass"))
    assert e2


def test_requeue_refuses_paths_that_are_not_in_a_group(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(14)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(15)})
    alone = str(library / "Show - S01E01.de.ass")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_paths([alone]) == 0
    requeue.assert_not_called()
    assert os.path.exists(alone)


def test_requeue_never_trashes_every_member_of_an_undecided_group(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(16)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(16)})
    both = [str(library / "Show - S01E01.de.ass"), str(library / "Show - S01E02.de.ass")]
    with patch("services.suspect_sidecars.requeue_videos"):
        assert audit.requeue_paths(both) == 1
    assert sum(os.path.exists(p) for p in both) == 1


# --- review 5 #7: only a release that names another episode is flagged ----------------


def test_one_match_does_not_flag_the_members_of_unknown_origin(library):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(17)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(17)})
    e3 = _episode(library, "Show - S01E03", {"de.ass": _ass(17)})
    _download(e1, "de", "Show S01E01")
    _download(e2, "de", "Show S01E01")  # names another episode
    (group,) = audit.scan_duplicate_dialogue().groups
    by_video = {m.video: m for m in group.members}
    assert by_video[e3].provenance == "unknown" and by_video[e3].flagged is False
    assert [m.video for m in group.members if m.flagged] == [e2]
    assert group.undecided is False


def test_a_match_next_to_unknown_members_only_leaves_the_pick_to_the_user(library):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(21)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(21)})
    _download(e1, "de", "Show S01E01")
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided is True
    assert next(m for m in group.members if m.video == e1).flagged is False


def test_a_special_that_repeats_a_season_episode_is_not_a_duplicate(library):
    """S00E05 is often the season episode again (a recap, a director's cut listing)."""
    _episode(library, "Show - S01E01", {"de.ass": _ass(22)})
    _episode(library, "Show - S00E05", {"de.ass": _ass(22)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_a_special_is_left_out_of_a_group_of_season_episodes(library):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(23)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(23)})
    _episode(library, "Show - S00E05", {"de.ass": _ass(23)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert {m.video for m in group.members} == {e1, e2}


# --- review 5 #9: the requeue re-checks the picked files' series, not the library --------


def test_requeue_reads_only_the_series_of_the_picked_files(library):
    show, other = library / "Show", library / "Other"
    show.mkdir(), other.mkdir()
    _episode(show, "Show - S01E01", {"de.ass": _ass(24)})
    _episode(show, "Show - S01E02", {"de.ass": _ass(24)})
    _episode(other, "Other - S01E01", {"de.ass": _ass(25)}, series=2)
    _episode(other, "Other - S01E02", {"de.ass": _ass(25)}, series=2)
    read = []
    real = audit._fingerprint_file
    with (
        patch("services.suspect_sidecars.requeue_videos"),
        patch.object(audit, "_fingerprint_file", side_effect=lambda p: read.append(p) or real(p)),
        patch.object(audit, "library_videos", side_effect=AssertionError("full listing")),
    ):
        assert audit.requeue_paths([str(show / "Show - S01E02.de.ass")]) == 1
    assert read and all(os.path.dirname(p) == str(show) for p in read)


def test_the_requeue_route_needs_an_explicit_selection(app_ctx, library):
    """Review 5 #4/#7: no bulk trash of everything the audit flags."""
    client = app_ctx.test_client()
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(27)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(27)})
    _download(e1, "de", "Show S01E01")
    _download(e2, "de", "Show S01E01")
    resp = client.post("/api/v1/repair/duplicate-dialogue/requeue", json={})
    assert resp.status_code == 400
    assert os.path.exists(library / "Show - S01E02.de.ass")


def test_route_lists_groups_and_requeues_by_path(app_ctx, library):
    client = app_ctx.test_client()
    _episode(library, "Show - S01E01", {"de.ass": _ass(19)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(19)})
    body = client.get("/api/v1/repair/duplicate-dialogue").get_json()
    assert body["count"] == 1
    assert body["capped"] is False
    assert len(body["groups"][0]["members"]) == 2
    bad = client.post("/api/v1/repair/duplicate-dialogue/requeue", json={"paths": "x"})
    assert bad.status_code == 400
    path = str(library / "Show - S01E02.de.ass")
    with patch("services.suspect_sidecars.requeue_videos"):
        ok = client.post("/api/v1/repair/duplicate-dialogue/requeue", json={"paths": [path]})
    assert ok.get_json() == {"requeued": 1}
