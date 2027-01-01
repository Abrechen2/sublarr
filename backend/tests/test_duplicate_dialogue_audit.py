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
    url = "/api/v1/repair/duplicate-dialogue"
    before = client.get(url).get_json()
    assert before["scanned"] is False and before["groups"] == []
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert client.post(f"{url}/run", json={}).status_code == 202
    body = client.get(url).get_json()
    assert body["scanned"] is True and body["job"]["running"] is False
    assert body["job"]["done"] == body["job"]["total"] == 2 and body["job"]["files_read"] == 2
    assert body["count"] == 1
    assert body["capped"] is False
    assert len(body["groups"][0]["members"]) == 2
    bad = client.post("/api/v1/repair/duplicate-dialogue/requeue", json={"paths": "x"})
    assert bad.status_code == 400
    path = str(library / "Show - S01E02.de.ass")
    with patch("services.suspect_sidecars.requeue_videos"):
        ok = client.post("/api/v1/repair/duplicate-dialogue/requeue", json={"paths": [path]})
    assert ok.get_json() == {"requeued": 1}


# --- near duplicates (real data 2026-12: 'Can a Boy-Girl Friendship Survive' E01/E02) ----


def _styled_ass(dialogue, typesetting=()):
    """``dialogue``: (start, end, text) in style Default; ``typesetting``: (start, end, text)
    in style TypePlaceholder."""
    head = _ass(0, n=0).decode()
    head = head.replace(
        "\n\n[Events]",
        "\nStyle: TypePlaceholder,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
        "0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1\n\n[Events]",
    )
    rows = [
        f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},{style},,0,0,0,,{text}"
        for style, lines in (("Default", dialogue), ("TypePlaceholder", typesetting))
        for a, b, text in lines
    ]
    return (head + "\n".join(rows) + "\n").encode()


def _talk(seed, n, start=20.0):
    rng = random.Random(seed)
    t, out = start, []
    for i in range(n):
        t += rng.uniform(2.0, 5.0)
        out.append((round(t, 2), round(t + 2, 2), f"Spoken line {seed}-{i} of the episode"))
    return out


def test_the_same_dialogue_with_other_typesetting_is_a_group(library):
    """416 dialogue lines the same; ~20 sign lines differ in end time, tags and text."""
    talk = _talk(1, 416)
    signs_a = [(30 + i * 40, 33 + i * 40, f"{{\\move(10,10,{i},20)}}Sign A{i}") for i in range(10)]
    signs_a += [(35 + i * 40, 36 + i * 40, "♪") for i in range(10)]
    signs_b = [(30 + i * 40, 39 + i * 40, f"{{\\move(10,10,{i},90)}}Sign B{i}") for i in range(10)]
    signs_b += [(35 + i * 40, 38 + i * 40, f"Board text {i}") for i in range(10)]
    longer_ends = [(a, b + 0.7, text) for a, b, text in talk]
    e1 = _episode(library, "Show - S01E01", {"de.ass": _styled_ass(talk, signs_a)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _styled_ass(longer_ends, signs_b)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert {m.video for m in group.members} == {e1, e2}
    assert group.similarity >= 0.95
    assert group.dialogue_lines >= 416


def test_a_few_changed_lines_are_a_near_group_and_say_so(library):
    talk = _talk(2, 300)
    edited = [
        (a, b, text + " (v2)") if i % 25 == 0 else (a, b, text)
        for i, (a, b, text) in enumerate(talk)
    ]
    _episode(library, "Show - S01E01", {"de.ass": _styled_ass(talk)})
    _episode(library, "Show - S01E02", {"de.ass": _styled_ass(edited)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.match == "near"
    assert 0.9 <= group.similarity < 1.0


def test_identical_dialogue_is_the_exact_class(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(31)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(31, header="Other")})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.match == "exact" and group.similarity == 1.0


def test_two_episodes_that_share_recap_and_opening_lines_are_not_grouped(library):
    recap = _talk(3, 40, start=5.0)
    one = recap + _talk(4, 260, start=200.0)
    two = recap + _talk(5, 260, start=200.0)
    _episode(library, "Show - S01E01", {"de.ass": _styled_ass(one)})
    _episode(library, "Show - S01E02", {"de.ass": _styled_ass(two)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_near_matching_does_not_compare_every_pair(library):
    """Candidates come from sketch buckets: 40 different episodes cost no pair check."""
    for i in range(1, 41):
        _episode(library, f"Show - S01E{i:02d}", {"de.ass": _styled_ass(_talk(100 + i, 80))})
    with patch.object(audit, "_jaccard", wraps=audit._jaccard) as jaccard:
        assert audit.scan_duplicate_dialogue().groups == []
    assert jaccard.call_count < 40


# --- groups without provenance: the embedded track says which member fits its video -----


def _srt_at(starts):
    def ts(s):
        ms = int(s * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    return "\n".join(
        f"{i + 1}\n{ts(t)} --> {ts(t + 2)}\nSpoken line number {i}\n" for i, t in enumerate(starts)
    ).encode()


def _times(seed, n=200):
    rng = random.Random(seed)
    t, out = 5.0, []
    for _ in range(n):
        t += rng.uniform(2.5, 9.0)
        out.append(round(t, 2))
    return out


def test_the_embedded_track_names_the_likely_owner_and_decides_the_group(library):
    """'The Familiar of Zero' S01E03 = S02E03: the same .de.srt, no download history."""
    own, other = _times(41), _times(42)
    e1 = _episode(library, "Show - S01E03", {"de.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E03", {"de.srt": _srt_at(own)})
    tracks = {e1: {"en": (0, own)}, e2: {"en": (0, other)}}
    with patch(
        "services.language_agreement_audit._embedded_by_language",
        side_effect=lambda video, skip, budget: tracks[video],
    ):
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    by_video = {m.video: m for m in group.members}
    assert group.undecided is False  # one member fits its video, the other does not
    assert by_video[e1].likely_owner is True and by_video[e1].flagged is False
    assert by_video[e2].likely_owner is False and by_video[e2].flagged is True
    assert by_video[e1].embedded_lift > by_video[e2].embedded_lift
    assert [m.episode for m in group.members] == ["S01E03", "S02E03"]


def test_without_an_embedded_track_the_ranking_stays_as_it_was(library):
    _episode(library, "Show - S01E03", {"de.srt": _srt_at(_times(43))})
    e2 = _episode(library, "Show - S02E03", {"de.srt": _srt_at(_times(43))})
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    assert not any(m.likely_owner for m in group.members)
    assert [m.video for m in group.members if m.flagged] == [e2]


def test_the_fingerprints_survive_a_restart(library, monkeypatch):
    """Real data: 4 minutes per 4000 files on a NAS — a restart must not start over."""
    from config import get_settings

    monkeypatch.setattr(get_settings(), "config_dir", str(library / "cfg"), raising=False)
    _episode(library, "Show - S01E01", {"de.ass": _ass(51)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(51)})
    assert audit.scan_duplicate_dialogue().files_read == 2
    assert (library / "cfg" / "cache" / audit.CACHE_FILE).is_file()
    # a new process: nothing in memory
    audit.clear_cache()
    monkeypatch.setattr(audit, "_cache_loaded", False)
    again = audit.scan_duplicate_dialogue()
    assert again.files_read == 0 and len(again.groups) == 1


def test_a_near_group_is_found_from_saved_sketches_too(library, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "config_dir", str(library / "cfg"), raising=False)
    talk = _talk(6, 300)
    edited = [(a, b, t + " x") if i % 30 == 0 else (a, b, t) for i, (a, b, t) in enumerate(talk)]
    _episode(library, "Show - S01E01", {"de.ass": _styled_ass(talk)})
    _episode(library, "Show - S01E02", {"de.ass": _styled_ass(edited)})
    audit.scan_duplicate_dialogue()
    audit.clear_cache()
    monkeypatch.setattr(audit, "_cache_loaded", False)
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.match == "near"


# --- the audit as a background job (real data: 4 minutes per 4000 files in one GET) ------


def test_the_get_never_scans(app_ctx, library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(61)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(61)})
    with patch.object(audit, "_fingerprint_file", side_effect=AssertionError("scanned")):
        body = app_ctx.test_client().get("/api/v1/repair/duplicate-dialogue").get_json()
    assert body["scanned"] is False and body["job"]["running"] is False


def test_a_second_run_is_refused_while_one_runs_and_it_can_be_cancelled(app_ctx, library):
    from services import audit_jobs

    client = app_ctx.test_client()
    url = "/api/v1/repair/duplicate-dialogue"
    held = []
    with patch("services.background_tasks.submit_background", side_effect=held.append):
        assert client.post(f"{url}/run", json={"language": "de"}).status_code == 202
        busy = client.post(f"{url}/run", json={})
        assert busy.status_code == 409 and busy.get_json()["code"] == "busy"
        assert client.get(url).get_json()["job"]["running"] is True
        assert client.post(f"{url}/cancel").get_json() == {"cancelling": True}
    for i in range(1, 4):
        _episode(library, f"Show - S01E0{i}", {"de.ass": _ass(62)})
    held[0]()  # the worker runs now and finds the cancel request
    state = audit_jobs.duplicate_dialogue.state()
    assert state["job"]["running"] is False and state["job"]["done"] == 0
    assert state["last"]["result"]["cancelled"] is True


def test_the_last_result_survives_a_restart(app_ctx, library, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    monkeypatch.setattr(get_settings(), "config_dir", str(library / "cfg"), raising=False)
    _episode(library, "Show - S01E01", {"de.ass": _ass(63)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(63)})
    client = app_ctx.test_client()
    url = "/api/v1/repair/duplicate-dialogue"
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        client.post(f"{url}/run", json={})
    fresh = audit_jobs.AuditJob("duplicate_dialogue")  # what a new process starts with
    monkeypatch.setattr(audit_jobs, "duplicate_dialogue", fresh)
    body = client.get(url).get_json()
    assert body["scanned"] is True and body["count"] == 1 and body["finished_at"]


def test_a_failed_pass_reports_its_error_and_keeps_the_last_result(app_ctx, library):
    from services import audit_jobs

    _episode(library, "Show - S01E01", {"de.ass": _ass(64)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(64)})
    client = app_ctx.test_client()
    url = "/api/v1/repair/duplicate-dialogue"
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        client.post(f"{url}/run", json={})
        with patch.dict(
            audit_jobs.RUNNERS,
            {"duplicate_dialogue": lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))},
        ):
            client.post(f"{url}/run", json={})
    body = client.get(url).get_json()
    assert body["job"]["error"] == "boom" and body["job"]["running"] is False
    assert body["count"] == 1


def test_a_repeated_section_is_ambiguous_and_never_flagged(library):
    """The same OP/recap block in two episodes is not one episode's copy of the other."""
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(40, n=25)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(40, n=25)})
    _download(e1, "de", "[Grp] Show - S01E01 [1080p]")
    _download(e2, "de", "[Grp] Show - S01E01 [1080p]")  # would flag e2 in a full file
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.ambiguous is True and group.undecided is True
    assert not any(m.flagged for m in group.members)
    assert group.as_dict()["ambiguous"] is True
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_paths([str(library / "Show - S01E02.de.ass")]) == 0
    requeue.assert_not_called()
    assert os.path.exists(library / "Show - S01E02.de.ass")


def test_a_full_length_match_is_not_ambiguous(library):
    _episode(library, "Show - S01E01", {"de.ass": _ass(41)})
    _episode(library, "Show - S01E02", {"de.ass": _ass(41)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.ambiguous is False


@pytest.mark.parametrize("link", [os.symlink, os.link], ids=["symlink", "hardlink"])
def test_a_linked_video_is_not_a_second_episode(library, link):
    e1 = _episode(library, "Show - S01E01", {"de.ass": _ass(42)})
    e2 = _episode(library, "Show - S01E02", {"de.ass": _ass(42)})
    os.unlink(e2)
    link(e1, e2)  # the same file under another episode's name
    assert audit.scan_duplicate_dialogue().groups == []


def test_a_multi_part_file_and_its_single_episode_are_one_episode(library):
    _episode(library, "Show - S01E01-E02", {"de.ass": _ass(43)})
    _episode(library, "Show - S01E01", {"de.ass": _ass(43)})
    assert audit.scan_duplicate_dialogue().groups == []


def test_a_multi_part_file_still_differs_from_a_later_episode(library):
    _episode(library, "Show - S01E01-E02", {"de.ass": _ass(44)})
    _episode(library, "Show - S01E03", {"de.ass": _ass(44)})
    assert len(audit.scan_duplicate_dialogue().groups) == 1


def test_requeue_bounds_the_list_and_the_scan_budget(library, app_ctx):
    too_many = [f"/tv/x/{i}.de.ass" for i in range(audit.MAX_REQUEUE_PATHS + 1)]
    with pytest.raises(ValueError):
        audit.requeue_paths(too_many)
    resp = app_ctx.test_client().post(
        "/api/v1/repair/duplicate-dialogue/requeue", json={"paths": too_many}
    )
    assert resp.status_code == 400
    seen = []
    real = audit._scan

    def spy(listing, language, max_files, **kw):
        seen.append(max_files)
        return real(listing, language, max_files, **kw)

    _episode(library, "Show - S01E01", {"de.ass": _ass(45)})
    with patch.object(audit, "_scan", spy):
        audit.requeue_paths([str(library / "Show - S01E01.de.ass")])
    assert seen == [audit.REQUEUE_MIN_FILES]  # a single pick still gets a season or two
    assert audit.REQUEUE_FILES_PER_PATH * audit.MAX_REQUEUE_PATHS <= 50000


def _sibling(library_dir, name, starts):
    (library_dir / f"{name}.en.srt").write_bytes(_srt_at(starts))


def _group_with_witnesses(library, own, other, **extra):
    """Two episodes with the same .de.srt; each has an English sidecar of its own timing."""
    e1 = _episode(library, "Show - S01E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(other)})
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    return e1, e2, group


def test_the_sidecar_of_another_language_tells_owner_from_stranger(library):
    e1, e2, group = _group_with_witnesses(library, _times(61), _times(62))
    by_video = {m.video: m for m in group.members}
    assert group.undecided is False
    assert by_video[e1].likely_owner is True and by_video[e1].flagged is False
    assert by_video[e2].flagged is True
    assert [e["kind"] for e in by_video[e2].evidence] == ["sibling"]
    assert by_video[e2].evidence[0]["verdict"] == "foreign"


def test_when_every_member_is_foreign_all_are_flagged_but_the_group_stays_undecided(library):
    own = _times(63)
    _episode(library, "Show - S01E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(_times(64))})
    _episode(library, "Show - S02E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(_times(65))})
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    assert group.undecided is True
    assert all(m.flagged and not m.likely_owner for m in group.members)


def test_dialogue_that_outlasts_the_video_is_foreign():
    from services import duplicate_dialogue_evidence as ev

    assert ev.runtime_evidence([10.0, 1500.0], 1400.0).verdict == ev.FOREIGN
    assert ev.runtime_evidence([10.0, 1420.0], 1400.0) is None  # inside the slack
    assert ev.runtime_evidence([10.0, 1500.0], None) is None


def test_an_ass_header_naming_another_episode_is_foreign_and_its_own_is_fitting(tmp_path):
    from services import duplicate_dialogue_evidence as ev

    path = tmp_path / "a.ass"
    path.write_bytes(_ass(1, 5, header="Show - S02E03 [Group]"))
    own = ev.header_evidence(str(path), lambda names: "match")
    other = ev.header_evidence(str(path), lambda names: "mismatch")
    unknown = ev.header_evidence(str(path), lambda names: "unknown")
    assert (own.verdict, other.verdict, unknown) == (ev.FITS, ev.FOREIGN, None)
    assert "S02E03" in own.detail


def test_a_witness_that_cannot_tell_says_nothing(library):
    own = _times(66)
    _episode(library, "Show - S01E03", {"de.srt": _srt_at(own)})
    _episode(library, "Show - S02E03", {"de.srt": _srt_at(own)})
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    assert group.undecided is True
    assert all(m.evidence == () for m in group.members)


def _video_bytes(path, size):
    with open(path, "r+b") as fh:
        fh.truncate(size)


def test_the_same_video_under_two_episodes_is_a_duplicate_video_not_a_wrong_subtitle(library):
    own = _times(70)
    e1 = _episode(library, "Show - S01E01", {"de.srt": _srt_at(own), "en.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E01", {"de.srt": _srt_at(own), "en.srt": _srt_at(own)})
    for video in (e1, e2):
        _video_bytes(video, 2_000_000)
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        groups = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    assert [g.duplicate_video for g in groups] == [True, True]  # de and en
    assert not any(m.flagged for g in groups for m in g.members)
    assert audit.acting_paths(groups, 1) == []


def test_videos_of_different_size_are_not_a_duplicate_video(library):
    own = _times(71)
    e1 = _episode(library, "Show - S01E01", {"de.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E01", {"de.srt": _srt_at(own)})
    _video_bytes(e1, 2_000_000)
    _video_bytes(e2, 2_100_000)
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.duplicate_video is False


def test_a_tiny_placeholder_is_never_taken_for_a_video(library):
    own = _times(72)
    _episode(library, "Show - S01E01", {"de.srt": _srt_at(own)})
    _episode(library, "Show - S02E01", {"de.srt": _srt_at(own)})  # both videos are 1 byte
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.duplicate_video is False


def _witnessed_group(library, foreign_witnesses):
    """S02E03's German file is foreign: its English sidecar disagrees, plus more witnesses."""
    own = _times(73)
    e1 = _episode(library, "Show - S01E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(_times(74))})
    tracks = {e1: {"en": (0, own)}, e2: {"en": (0, _times(75))}}
    if foreign_witnesses >= 3:
        _download(e2, "de", "Show.S05E09.1080p", source="provider")  # history: another episode
    with patch(
        "services.language_agreement_audit._embedded_by_language",
        side_effect=lambda video, skip, budget: tracks[video] if foreign_witnesses >= 2 else {},
    ):
        return e1, e2, audit.scan_duplicate_dialogue(rank_embedded=True).groups


def _witness_tracks(e1, e2):
    return {e1: {"en": (0, _times(73))}, e2: {"en": (0, _times(75))}}


def test_acting_needs_as_many_foreign_witnesses_as_the_setting_says(library):
    _e1, e2, groups = _witnessed_group(library, 3)
    stranger = next(m for g in groups for m in g.members if m.video == e2)
    kinds = sorted(e["kind"] for e in stranger.evidence if e["verdict"] == "foreign")
    assert kinds == ["embedded", "history", "sibling"]
    assert audit.acting_paths(groups, 3) == [stranger.sidecar]
    assert audit.acting_paths(groups, 4) == []


def test_a_file_that_one_witness_vouches_for_is_never_acted_on(library):
    own = _times(76)
    _episode(library, "Show - S01E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(own)})
    e2 = _episode(library, "Show - S02E03", {"de.srt": _srt_at(own), "en.srt": _srt_at(_times(77))})
    _download(e2, "de", "Show - S02E03.1080p", source="provider")  # history says: its own
    with patch("services.language_agreement_audit._embedded_by_language", return_value={}):
        groups = audit.scan_duplicate_dialogue(rank_embedded=True).groups
    assert audit.acting_paths(groups, 1) == []  # a vouched-for file keeps the group undecided


def test_auto_requeue_moves_only_what_qualifies_and_reports_it(library):
    _e1, e2, groups = _witnessed_group(library, 3)
    scan = audit.DuplicateScan(groups=groups)
    seen = []
    with patch.object(
        audit, "requeue_paths", side_effect=lambda paths, **kw: seen.append(paths) or len(paths)
    ):
        done = audit.auto_requeue(scan, 3)
        none = audit.auto_requeue(scan, 5)
    assert done == {"candidates": 1, "requeued": 1, "min_witnesses": 3}
    assert none["requeued"] == 0 and len(seen) == 1


def test_the_job_acts_only_in_auto_mode(app_ctx, library, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    e1, e2, _ = _witnessed_group(library, 3)
    tracks = _witness_tracks(e1, e2)
    results = {}
    for mode in ("ask", "auto"):
        monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", mode, raising=False)
        monkeypatch.setattr(get_settings(), "duplicate_dialogue_min_witnesses", 3, raising=False)
        with (
            patch.object(audit, "requeue_paths", return_value=1),
            patch(
                "services.language_agreement_audit._embedded_by_language",
                side_effect=lambda video, skip, budget: tracks[video],
            ),
        ):
            results[mode] = audit_jobs._run_duplicate_dialogue(
                {"scheduled": True}, lambda *a, **k: None, lambda: False
            )
    assert "auto_requeued" not in results["ask"]
    assert "auto_requeued" in results["auto"]


def test_the_weekly_tick_does_nothing_while_the_mode_is_off(app_ctx, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "off", raising=False)
    assert audit_jobs.duplicate_dialogue_scan_tick() == {"started": False, "reason": "off"}
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "ask", raising=False)
    with patch.object(audit_jobs, "start", return_value=True) as started:
        out = audit_jobs.duplicate_dialogue_scan_tick()
    assert out == {"started": True, "mode": "ask"} and started.call_count == 1


# --- Issue #88: guards around moving files -------------------------------------------


def _member(name, *, foreign=1, flagged=True):
    evidence = tuple(
        {"kind": "sibling", "verdict": "foreign", "detail": ""} for _ in range(foreign)
    )
    return audit.DuplicateMember(
        video=f"/m/{name}.mkv",
        sidecar=f"/m/{name}.de.srt",
        episode=name,
        modified_at=1.0,
        size_bytes=10,
        provenance="mismatch",
        release="x",
        flagged=flagged,
        evidence=evidence,
    )


def _synthetic_group(*members, **kw):
    return audit.DuplicateGroup(
        series="S",
        language="de",
        format="srt",
        dialogue_lines=60,
        undecided=kw.pop("undecided", False),
        members=tuple(members),
        **kw,
    )


def test_acting_never_takes_every_copy_of_a_group():
    group = _synthetic_group(_member("E01"), _member("E02"))
    assert audit.acting_paths([group], 1) == []  # no owner is established: nothing moves


def test_acting_still_takes_a_foreign_copy_next_to_an_unflagged_owner():
    owner = _member("E01", foreign=0, flagged=False)
    group = _synthetic_group(owner, _member("E02"))
    assert audit.acting_paths([group], 1) == ["/m/E02.de.srt"]


def _on_disk(library, *members):
    from dataclasses import replace

    from utils.file_revision import file_sha256

    result = []
    for member in members:
        path = library / os.path.basename(member.sidecar)
        path.write_bytes(b"identical subtitle")
        result.append(replace(member, sidecar=str(path), sha256=file_sha256(str(path))))
    return _synthetic_group(*result)


def test_a_manual_requeue_keeps_one_copy_of_a_decided_group_too(library):
    group = _on_disk(library, _member("E01"), _member("E02"))
    picked = [m.sidecar for m in group.members]
    with (
        patch.object(audit, "_scan", return_value=audit.DuplicateScan(groups=[group])),
        patch.object(audit, "_series_of", return_value={}),
        patch.object(
            audit, "_requeue", side_effect=lambda chosen, lang, **kw: len(chosen)
        ) as moved,
    ):
        assert audit.requeue_paths(picked) == 1
    assert len(moved.call_args.args[0]) == 1


def test_a_manual_requeue_refuses_the_files_of_a_duplicate_video_group():
    group = _synthetic_group(_member("E01"), _member("E02"), duplicate_video=True)
    with (
        patch.object(audit, "_scan", return_value=audit.DuplicateScan(groups=[group])),
        patch.object(audit, "_series_of", return_value={}),
        patch.object(audit, "_requeue", return_value=0) as moved,
    ):
        audit.requeue_paths(["/m/E01.de.srt"])
    assert moved.call_args.args[0] == []


def test_a_stop_after_the_scan_moves_nothing_and_reports_a_cancelled_job(
    app_ctx, library, monkeypatch
):
    from config import get_settings
    from services import audit_jobs

    e1, e2, _ = _witnessed_group(library, 3)
    tracks = _witness_tracks(e1, e2)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "auto", raising=False)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_min_witnesses", 3, raising=False)
    stop_after_scan = {"on": False}

    def should_stop():
        return stop_after_scan["on"]

    real_build = audit._build_groups

    def build_then_stop(*a, **k):
        out = real_build(*a, **k)
        stop_after_scan["on"] = True  # the stop arrives while the groups are evaluated
        return out

    with (
        patch.object(audit, "_build_groups", side_effect=build_then_stop),
        patch.object(audit, "requeue_paths", return_value=1) as moved,
        patch(
            "services.language_agreement_audit._embedded_by_language",
            side_effect=lambda video, skip, budget: tracks[video],
        ),
    ):
        result = audit_jobs._run_duplicate_dialogue(
            {"scheduled": True}, lambda *a, **k: None, should_stop
        )
    assert moved.call_count == 0
    assert result["cancelled"] is True and "auto_requeued" not in result


def test_a_manual_scan_never_acts_even_in_auto_mode(app_ctx, library, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    e1, e2, _ = _witnessed_group(library, 3)
    tracks = _witness_tracks(e1, e2)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "auto", raising=False)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_min_witnesses", 3, raising=False)
    with (
        patch.object(audit, "requeue_paths", return_value=1) as moved,
        patch(
            "services.language_agreement_audit._embedded_by_language",
            side_effect=lambda video, skip, budget: tracks[video],
        ),
    ):
        manual = audit_jobs._run_duplicate_dialogue({}, lambda *a, **k: None, lambda: False)
        scheduled = audit_jobs._run_duplicate_dialogue(
            {"scheduled": True}, lambda *a, **k: None, lambda: False
        )
    assert "auto_requeued" not in manual
    assert "auto_requeued" in scheduled and moved.call_count == 1


def test_files_the_automation_moved_leave_the_stored_result(app_ctx, library, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    e1, e2, _groups = _witnessed_group(library, 3)
    tracks = _witness_tracks(e1, e2)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "auto", raising=False)
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_min_witnesses", 3, raising=False)

    def really_move(paths, **kw):
        for p in paths:
            os.remove(p)
        return len(paths)

    with (
        patch.object(audit, "requeue_paths", side_effect=really_move),
        patch(
            "services.language_agreement_audit._embedded_by_language",
            side_effect=lambda video, skip, budget: tracks[video],
        ),
    ):
        result = audit_jobs._run_duplicate_dialogue(
            {"scheduled": True}, lambda *a, **k: None, lambda: False
        )
    listed = [m["video"] for g in result["groups"] for m in g["members"]]
    assert e2 not in listed


def test_auto_stops_during_the_second_scan_before_trashing(app_ctx, monkeypatch):
    from config import get_settings
    from services import audit_jobs

    group = _synthetic_group(_member("E01", foreign=0, flagged=False), _member("E02"))
    scan = audit.DuplicateScan(groups=[group])
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_mode", "auto")
    monkeypatch.setattr(get_settings(), "duplicate_dialogue_min_witnesses", 1)
    stopped = False

    def stop_during_recheck(*args, **kwargs):
        nonlocal stopped
        stopped = True
        return audit.DuplicateScan(groups=[group])

    with (
        patch.object(audit, "scan_duplicate_dialogue", return_value=scan),
        patch.object(audit, "_series_of", return_value={}),
        patch.object(audit, "_scan", side_effect=stop_during_recheck),
        patch("services.sidecar_trash.trash_batch", return_value=[]) as trash,
    ):
        result = audit_jobs._run_duplicate_dialogue({"scheduled": True}, None, lambda: stopped)
    trash.assert_not_called()
    assert result["cancelled"] is True


def test_auto_does_not_move_either_copy_when_ownership_changes():
    initial = _synthetic_group(_member("E01", foreign=0, flagged=False), _member("E02"))
    fresh = _synthetic_group(_member("E01"), _member("E02", foreign=0, flagged=False))
    with (
        patch.object(audit, "_series_of", return_value={}),
        patch.object(audit, "_scan", return_value=audit.DuplicateScan(groups=[fresh])),
        patch("services.sidecar_trash.trash_batch", return_value=[]) as trash,
    ):
        audit.auto_requeue(audit.DuplicateScan(groups=[initial]), 1)
    trash.assert_not_called()


@pytest.mark.parametrize("still_foreign", [False, True])
def test_auto_rechecks_the_embedded_witness_and_quorum(library, still_foreign):
    e1, e2, groups = _witnessed_group(library, 3)
    tracks = _witness_tracks(e1, e2)
    if not still_foreign:
        tracks[e2] = {}
    with (
        patch(
            "services.language_agreement_audit._embedded_by_language",
            side_effect=lambda video, skip, budget: tracks[video],
        ),
        patch("services.sidecar_trash.trash_batch", return_value=[]) as trash,
    ):
        audit.auto_requeue(audit.DuplicateScan(groups=groups), 3)
    if still_foreign:
        assert trash.call_args.args[0] == audit.acting_paths(groups, 3)
    else:
        trash.assert_not_called()


def test_auto_stop_between_files_requeues_only_the_moved_file(library):
    group = _on_disk(
        library, _member("E01", foreign=0, flagged=False), _member("E02"), _member("E03")
    )
    scan = audit.DuplicateScan(groups=[group])
    with (
        patch.object(audit, "_series_of", return_value={}),
        patch.object(audit, "_scan", return_value=audit.DuplicateScan(groups=[group])),
        patch("services.sidecar_trash.write_manifest") as manifest,
        patch("services.sidecar_trash._record_batch"),
        patch("services.sidecar_trash.trash_sidecar", return_value=("trashed", None)) as move,
        patch("services.suspect_sidecars.requeue_videos") as search,
    ):
        result = audit.auto_requeue(scan, 1, should_stop=lambda: move.called)
    assert scan.cancelled and result["requeued"] == 1
    assert move.call_count == 1
    assert len(manifest.call_args.args[2]) == 1
    search.assert_called_once_with([("/m/E02.mkv", "de")])


def test_auto_skips_an_incomplete_recheck():
    group = _synthetic_group(_member("E01", foreign=0, flagged=False), _member("E02"))
    with (
        patch.object(audit, "_series_of", return_value={}),
        patch.object(audit, "_scan", return_value=audit.DuplicateScan(groups=[group], capped=True)),
        patch("services.sidecar_trash.trash_batch", return_value=[]) as trash,
    ):
        audit.auto_requeue(audit.DuplicateScan(groups=[group]), 1)
    trash.assert_not_called()


@pytest.mark.parametrize("changed", [1, 2])
def test_requeue_rechecks_both_sides_of_a_cached_duplicate(library, changed):
    """No stale cache hit may trash a subtitle, even when it is the witness that changed."""
    for episode in (1, 2):
        _episode(library, f"Show - S01E0{episode}", {"de.ass": _ass(13)})
    assert len(audit.scan_duplicate_dialogue().groups) == 1
    path = library / f"Show - S01E0{changed}.de.ass"
    stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b"Sentence", b"Argument"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    selected = library / "Show - S01E01.de.ass"
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_paths([str(selected)]) == 0
    assert selected.is_file()
    requeue.assert_not_called()


def test_requeue_skips_only_a_header_change_since_the_displayed_scan(app_ctx, library):
    client = app_ctx.test_client()
    for episode in (1, 2):
        _episode(library, f"Show - S01E0{episode}", {"de.ass": _ass(19)})
    url = "/api/v1/repair/duplicate-dialogue"
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert client.post(f"{url}/run", json={}).status_code == 202
    path = library / "Show - S01E02.de.ass"
    st = path.stat()
    path.write_bytes(_ass(19, header="Revision"))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with patch("services.suspect_sidecars.requeue_videos"):
        response = client.post(f"{url}/requeue", json={"paths": [str(path)]})
    assert response.get_json() == {"requeued": 0}
    assert path.is_file()


def _srt(seed: int, n: int = 60, offset: float = 1.3) -> bytes:
    """The same spoken text as ``_ass(seed)`` at other times: another release of it."""
    rng = random.Random(seed + 1000)
    blocks, t = [], 5.0 + offset
    for i in range(n):
        t += rng.uniform(2.5, 9.0)

        def stamp(sec: float) -> str:
            ms = round(sec * 1000)
            return (
                f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
            )

        blocks.append(f"{i + 1}\n{stamp(t)} --> {stamp(t + 2)}\nSentence {seed}-{i} said aloud\n")
    return "\n".join(blocks).encode()


def test_the_owner_in_another_format_decides_the_group(library):
    _episode(library, "Show - S01E13", {"de.srt": _srt(21)})
    copies = [_episode(library, f"Show - S02E0{n}", {"de.ass": _ass(21)}) for n in (2, 3, 5)]
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.format == "ass" and group.undecided is False
    assert {m.video for m in group.members if m.flagged} == set(copies)
    detail = group.members[0].evidence[0]
    assert detail["kind"] == "owner_elsewhere" and "S01E13" in detail["detail"]


def test_a_sidecar_of_another_format_with_other_words_names_no_owner(library):
    _episode(library, "Show - S01E13", {"de.srt": _srt(22)})
    _episode(library, "Show - S02E02", {"de.ass": _ass(21)})
    _episode(library, "Show - S02E03", {"de.ass": _ass(21)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided is True


def test_an_owner_is_not_named_when_two_candidates_fit(library):
    _episode(library, "Show - S01E13", {"de.srt": _srt(21)})
    _episode(library, "Show - S01E14", {"de.srt": _srt(21, offset=2.0)})
    _episode(library, "Show - S02E02", {"de.ass": _ass(21)})
    _episode(library, "Show - S02E03", {"de.ass": _ass(21)})
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided is True


def _season_rows(size):
    return [{"seasonNumber": 1, "episodeNumber": n} for n in range(1, size + 1)]


def test_season_sizes_identify_all_copies_and_one_owner(library):
    shared = _ass(81, header="Show S01E16")
    owner = _episode(library, "Show S01E16", {"de.ass": shared})
    copies = [
        _episode(library, f"Show S02E{number:02}", {"de.ass": shared})
        for number in [*range(1, 19), 20, 21, 25, 26]
    ]
    for video in [owner, *copies]:
        _download(video, "de", "Show S01E16")
    with (
        patch("sonarr_client.get_sonarr_client") as client,
        patch("services.language_agreement_audit._embedded_by_language", return_value={}),
        patch("subtitle_plausibility.video_duration_s", return_value=None),
    ):
        sonarr = client.return_value
        sonarr.list_series.return_value = []
        sonarr.get_episodes.return_value = _season_rows(26)
        (group,) = audit.scan_duplicate_dialogue(rank_embedded=True).groups
        assert {m.video for m in group.members if m.flagged} == set(copies)
        assert [m.video for m in group.members if m.likely_owner] == [owner]
        assert all(m.provenance == "mismatch" for m in group.members if m.flagged)
        assert len(audit.acting_paths([group], 2)) == len(copies)
        assert audit.acting_paths([group], 3) == []
        sonarr.get_episodes.assert_called_once_with(1)
        # Recheck the quorum with fresh data. With 11 earlier episodes, E05 might fit.
        sonarr.get_episodes.return_value = _season_rows(11)
        path = library / "Show S02E05.de.ass"
        assert audit.requeue_paths([str(path)], min_witnesses=2) == 0
        assert path.read_bytes() == shared
        assert sonarr.get_episodes.call_count == 2


@pytest.mark.parametrize(
    ("episode", "rows"),
    [
        ("S02E05", _season_rows(11)),
        ("S02E05-E06", _season_rows(10)),
        ("S03E05", _season_rows(26)),  # season 2 missing
        ("S02E05", _season_rows(26)[1:]),  # incomplete numbering
        (
            "S02E05",
            _season_rows(26)
            + [{"seasonNumber": 2, "episodeNumber": 5, "absoluteEpisodeNumber": 16}],
        ),
        ("S02E05", None),
    ],
)
def test_a_possible_absolute_number_is_not_a_foreign_vote(library, episode, rows):
    _episode(library, "Show S01E16", {"de.ass": _ass(82)})
    video = _episode(library, f"Show {episode}", {"de.ass": _ass(82)})
    _download(video, "de", "Show S01E16")
    with patch("sonarr_client.get_sonarr_client") as client:
        sonarr = client.return_value
        sonarr.list_series.return_value = []
        if rows is None:
            sonarr.get_episodes.side_effect = TimeoutError
        else:
            sonarr.get_episodes.return_value = rows
        (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided
    assert next(m for m in group.members if m.video == video).provenance == "unknown"
    assert not any(m.likely_owner for m in group.members)


def test_same_series_id_uses_each_instances_numbering(library):
    from unittest.mock import Mock

    listing = {}
    clients = {}
    for name, size in (("Main", 26), ("Other", 11)):
        owner = _episode(library, f"{name} S01E16", {"de.ass": _ass(83)})
        video = _episode(library, f"{name} S02E05", {"de.ass": _ass(83)})
        _download(video, "de", "Show S01E16")
        listing[f"{'' if name == 'Main' else name}|sonarr|7"] = [owner, video]
        clients[name] = Mock()
        clients[name].get_episodes.return_value = _season_rows(size)
    with (
        patch("services.instance_scope.default_instance_name", return_value="Main"),
        patch("config.get_sonarr_instances", return_value=[{"name": n} for n in reversed(clients)]),
        patch("sonarr_client.get_sonarr_client", side_effect=clients.__getitem__),
    ):
        groups = audit._scan(listing, None, 100).groups
    assert {m.video: m.provenance for g in groups for m in g.members if m.episode == "S02E05"} == {
        str(library / "Main S02E05.mkv"): "mismatch",
        str(library / "Other S02E05.mkv"): "unknown",
    }


@pytest.mark.parametrize("recorded", [True, False])
def test_an_old_download_does_not_vote_against_a_replacement(library, recorded):
    from db.models.cleanup import SubtitleHash

    _episode(library, "Show S01E01", {"de.ass": _ass(84)})
    video = _episode(library, "Show S01E02", {"de.ass": _ass(84)})
    _download(video, "de", "Show S01E01")
    path = library / "Show S01E02.de.ass"
    if recorded:
        db.session.add(
            SubtitleHash(
                file_path=str(path),
                content_hash="x",
                file_size=1,
                format="ass",
                last_scanned=datetime.now(UTC),
                download_output_sha="a" * 64,
            )
        )
        db.session.commit()
    else:
        later = path.stat().st_mtime + 3600
        os.utime(path, (later, later))
    (group,) = audit.scan_duplicate_dialogue().groups
    assert group.undecided
    assert next(m for m in group.members if m.video == video).provenance == "unknown"


def test_a_bare_number_does_not_hide_a_cross_format_owner(library):
    _episode(library, "Show S01E13", {"de.srt": _srt(85)})
    for n in (2, 3, 5, 7, 9, 10, 11, 12, 13):
        video = _episode(library, f"Show S02E{n:02}", {"de.ass": _ass(85)})
        _download(video, "de", "Show - 13 [720p]")
    (group,) = audit.scan_duplicate_dialogue().groups
    assert not group.undecided and len(group.members) == 9
    assert all(m.flagged and "S01E13" in m.evidence[0]["detail"] for m in group.members)
    assert audit.acting_paths([group], 1) == []


@pytest.mark.parametrize("series", ["|standalone|7", "|folder|show", "Removed|sonarr|7"])
def test_missing_instance_never_borrows_the_default_series(series):
    with (
        patch("config.get_sonarr_instances", return_value=[{"name": "Main"}]),
        patch("sonarr_client.get_sonarr_client") as client,
    ):
        assert audit.SeriesNumbering(series).may_be_absolute(2, [5], {16})
        client.assert_not_called()
