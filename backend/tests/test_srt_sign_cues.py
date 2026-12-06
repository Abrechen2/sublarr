"""Sign cues inside a full SRT are found and cut out; the dialogue stays (Leadale, 2026-12-06).

Invented dialogue. A sign is a short label cue that overlaps speech for seconds.
"""

from __future__ import annotations

import os

import pytest

from services.srt_sign_audit import clean_sidecar, clean_sidecars, finding_for
from services.srt_sign_cues import find_sign_cues, parse_srt, remove_cues


def _ts(ms: int) -> str:
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, milli = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def _srt(cues: list[tuple[int, int, str]], *, crlf=False, bom=False) -> str:
    cues = sorted(cues)
    out = "\n\n".join(
        f"{i}\n{_ts(a)} --> {_ts(b)}\n{text}" for i, (a, b, text) in enumerate(cues, 1)
    )
    out += "\n\n"
    if crlf:
        out = out.replace("\n", "\r\n")
    return ("﻿" if bom else "") + out


def _dialogue(n=60):
    """n speech cues, two seconds apart, each of several words."""
    return [(i * 2500, i * 2500 + 2000, f"Das ist der Satz Nummer {i}.") for i in range(n)]


def _with_signs(signs, **kw):
    return _srt(_dialogue() + signs, **kw)


def _found(text):
    return find_sign_cues(parse_srt(text))


def test_a_sign_with_two_signals_is_strong():
    text = _with_signs([(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")])
    signs = _found(text)
    assert [s.text for s in signs] == ["Sakai", "Sakai"]
    assert {s.confidence for s in signs} == {"strong"}
    assert "repeated" in signs[0].reason and "spans_speech" in signs[0].reason


def test_a_sign_shows_the_speech_it_hides():
    (sign,) = _found(_with_signs([(10_000, 20_000, "Luvrogue")]))
    assert "Das ist der Satz Nummer" in sign.under


def test_a_label_pattern_alone_is_strong():
    (sign,) = _found(_with_signs([(10_100, 11_900, "Arbeitsplatz: Magiergilde")]))
    assert sign.confidence == "strong" and sign.reason == "label"


def test_one_signal_is_only_possible():
    (once,) = _found(_with_signs([(10_200, 11_800, "Hornbär")]))
    assert (once.confidence, once.reason) == ("possible", "over_speech")
    (twice,) = _found(_with_signs([(10_000, 16_000, "Sakai")]))
    assert twice.confidence == "strong"  # long, slow and over several lines
    repeated = _found(_with_signs([(10_200, 11_800, "Kuma"), (50_200, 51_800, "Kuma")]))
    assert {s.confidence for s in repeated} == {"possible"}


def test_credits_and_episode_cards_are_no_signs():
    cards = [
        (10_000, 14_000, "Projektleitung: Max Muster"),
        (30_000, 34_000, "Vorschau"),
        (50_000, 54_000, "Folge 10"),
    ]
    assert _found(_with_signs(cards)) == []


def test_an_interjection_over_speech_is_no_sign():
    assert _found(_with_signs([(10_200, 11_800, "Ja"), (30_200, 31_800, "Hm")])) == []


def test_dialogue_with_punctuation_or_a_dash_is_no_sign():
    extra = [(10_200, 11_800, "Warte!"), (30_200, 31_800, "Nein."), (50_200, 51_800, "- Ja")]
    assert _found(_with_signs(extra)) == []


def test_a_label_that_overlaps_no_speech_is_left_alone():
    quiet = _dialogue() + [(200_000, 204_000, "Item-Box")]
    assert _found(_srt(quiet)) == []


def test_a_file_that_is_mostly_labels_is_not_touched():
    labels = [(i * 2500 + 100, i * 2500 + 1900, f"Name{i}") for i in range(20)]
    assert _found(_srt(_dialogue() + labels)) == []


def test_a_short_file_is_not_judged():
    cues = _dialogue(10) + [(2_000, 8_000, "Sakai"), (12_000, 14_000, "Sakai")]
    assert _found(_srt(cues)) == []


def test_removing_keeps_every_other_cue_and_renumbers():
    text = _with_signs([(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")])
    signs = _found(text)
    out = remove_cues(text, {s.position for s in signs})
    before, after = parse_srt(text), parse_srt(out)
    assert len(after) == len(before) - 2
    assert [c.text for c in after] == [c.text for c in before if c.text != "Sakai"]
    assert "Sakai" not in out
    assert out.startswith("1\n") and f"\n{len(after)}\n" in out


def test_removing_keeps_line_endings_bom_and_italics():
    cues = _dialogue() + [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    cues[0] = (cues[0][0], cues[0][1], "<i>Das ist kursiv.</i>")
    text = _srt(cues, crlf=True, bom=True)
    out = remove_cues(text, {s.position for s in _found(text)})
    assert out.startswith("﻿") and "\r\n" in out and "\n" not in out.replace("\r\n", "")
    assert "<i>Das ist kursiv.</i>" in out


def _ass(dialogue, signs, style="Sign", *, shift_ms=0):
    """An ASS whose dialogue events sit at ``dialogue`` and whose signs at ``signs`` times."""

    def stamp(ms):
        ms = max(ms + shift_ms, 0)
        h, rest = divmod(ms, 3_600_000)
        m, rest = divmod(rest, 60_000)
        sec, milli = divmod(rest, 1000)
        return f"{h}:{m:02d}:{sec:02d}.{milli // 10:02d}"

    head = (
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        + "".join(
            f"Style: {n},Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,"
            "0,0,1,2,2,2,10,10,10,1\n"
            for n in ("Default", style)
        )
        + "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    body = "".join(
        f"Dialogue: 0,{stamp(a)},{stamp(b)},Default,,0,0,0,,{t}\n" for a, b, t in dialogue
    )
    body += "".join(f"Dialogue: 1,{stamp(a)},{stamp(b)},{style},,0,0,0,,{t}\n" for a, b, t in signs)
    return head + body


def _library_with_ass(folder, srt_cues, signs, **kw):
    """A video, its German SRT and an English ASS that typesets ``signs`` as signs."""
    video = folder / "Show - S01E06.mkv"
    video.write_bytes(b"x")
    srt = _sidecar(folder, _srt(srt_cues))
    ass = folder / "Show - S01E06.en.ass"
    ass.write_text(_ass(_dialogue(), [(a, b, "Sakai") for a, b, _t in signs], **kw), "utf-8")
    return video, srt


# --- cleaning a file -----------------------------------------------------------------


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    return tmp_path


def _sidecar(folder, text, name="Show - S01E06.de.srt"):
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


SIGNS = [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]


def _clean(path, positions=None):
    """Clean ``positions`` (default: every sign found now) of ``path`` as the route does."""
    text = path.read_text(encoding="utf-8")
    finding = finding_for("v.mkv", str(path), "de")
    picked = positions if positions is not None else {s.position for s in _found(text)}
    return clean_sidecar(str(path), picked, finding.sha256 if finding else "0" * 64)


def test_cleaning_writes_the_file_without_signs_and_keeps_the_original(library):
    path = _sidecar(library, _with_signs(SIGNS))
    original = path.read_bytes()
    assert _clean(path) == "cleaned"
    assert "Sakai" not in path.read_text(encoding="utf-8")
    backup = library / ".sublarr" / "backups" / "Show - S01E06.de.bak.srt"
    assert backup.read_bytes() == original


def test_a_second_cleaning_keeps_the_first_backup_and_saves_another_copy(library):
    path = _sidecar(library, _with_signs(SIGNS))
    original = path.read_bytes()
    _clean(path)
    path.write_text(_with_signs([(100_000, 106_000, "Luvrogue")]), encoding="utf-8")
    assert _clean(path) == "cleaned"
    folder = library / ".sublarr" / "backups"
    assert (folder / "Show - S01E06.de.bak.srt").read_bytes() == original
    assert len(list(folder.glob("*.signs*.bak.srt"))) == 1
    assert "Luvrogue" not in path.read_text(encoding="utf-8")


def test_two_dated_backups_never_share_a_name(library):
    from services.srt_sign_audit import _backup

    path = _sidecar(library, _with_signs(SIGNS))
    first, second, third = (_backup(str(path)) for _ in range(3))
    assert len({first, second, third}) == 3 and all(
        os.path.exists(p) for p in (first, second, third)
    )


def test_a_file_changed_since_the_scan_is_skipped(library):
    path = _sidecar(library, _with_signs(SIGNS))
    finding = finding_for("v.mkv", str(path), "de")
    path.write_text(_with_signs(SIGNS) + "\n", encoding="utf-8")
    picked = {s.position for s in finding.signs}
    assert clean_sidecar(str(path), picked, finding.sha256) == "changed"
    assert "Sakai" in path.read_text(encoding="utf-8")


def test_the_same_size_and_time_but_other_bytes_is_still_changed(library):
    path = _sidecar(library, _with_signs(SIGNS))
    finding = finding_for("v.mkv", str(path), "de")
    stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b"Satz", b"Sat2"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    picked = {s.position for s in finding.signs}
    assert clean_sidecar(str(path), picked, finding.sha256) == "changed"


def test_only_the_picked_positions_go(library):
    path = _sidecar(library, _with_signs(SIGNS))
    signs = _found(path.read_text(encoding="utf-8"))
    assert _clean(path, {signs[0].position}) == "cleaned"
    assert path.read_text(encoding="utf-8").count("Sakai") == 1


def test_a_position_that_is_no_sign_is_never_removed(library):
    path = _sidecar(library, _with_signs(SIGNS))
    before = path.read_bytes()
    assert _clean(path, {0, 1, 2}) == "nothing"
    assert path.read_bytes() == before


def test_possible_signs_go_only_when_picked(library):
    path = _sidecar(library, _with_signs([(10_200, 11_800, "Hornbär")]))
    (sign,) = _found(path.read_text(encoding="utf-8"))
    assert _clean(path, {sign.position}) == "cleaned"
    assert "Hornbär" not in path.read_text(encoding="utf-8")


def test_a_file_outside_the_media_directory_is_refused(library, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "x.de.srt"
    outside.write_text(_with_signs(SIGNS), encoding="utf-8")
    assert clean_sidecar(str(outside), {0}, "0" * 64) == "unsafe"
    assert "Sakai" in outside.read_text(encoding="utf-8")


def test_a_non_srt_file_is_refused(library):
    path = library / "x.de.ass"
    path.write_text("[Script Info]\n", encoding="utf-8")
    assert clean_sidecar(str(path), {0}, "0" * 64) == "unsafe"


def test_a_file_without_signs_is_left_alone(library):
    path = _sidecar(library, _srt(_dialogue()))
    before = path.read_bytes()
    assert _clean(path, {0}) == "changed"  # no finding, so no scan to match
    assert path.read_bytes() == before
    assert not (library / ".sublarr").exists()


def test_the_batch_counts_each_outcome(library):
    good = _sidecar(library, _with_signs(SIGNS), "a.de.srt")
    plain = _sidecar(library, _srt(_dialogue()), "b.de.srt")
    digest = finding_for("v.mkv", str(good), "de").sha256
    picked = [s.position for s in finding_for("v.mkv", str(good), "de").signs]
    result = clean_sidecars(
        [
            {"path": str(good), "positions": picked, "sha256": digest},
            {"path": str(plain), "positions": [0], "sha256": "0" * 64},
        ]
    )
    assert result == {"cleaned": 1, "changed": 1}


def test_the_route_refuses_malformed_items(app_ctx):
    client = app_ctx.test_client()
    ok = {"path": "a", "positions": [1], "sha256": "0" * 64}
    for body in (
        {},
        {"items": []},
        {"items": [{"path": 3}]},
        {"items": [{**ok, "positions": ["x"]}]},
        {"items": [{**ok, "positions": [True]}]},
        {"items": [{**ok, "positions": []}]},
        {"items": [{"path": "a", "sha256": "0" * 64}]},  # nothing named: nothing is chosen
        {"items": [{**ok, "sha256": "short"}]},
    ):
        assert client.post("/api/v1/repair/sign-cues/clean", json=body).status_code == 400


# --- keep list, automatic mode, review text ------------------------------------------


def test_a_kept_text_is_never_taken_for_a_sign():
    text = _with_signs([(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")])
    assert _found(text) and find_sign_cues(parse_srt(text), frozenset({"sakai"})) == []


def test_the_keep_list_is_read_from_the_setting(library, monkeypatch):
    from config import get_settings
    from services.srt_sign_audit import keep_texts

    monkeypatch.setattr(
        get_settings(), "sign_cue_keep_texts", "Sakai\n\n  Item-Box ", raising=False
    )
    assert keep_texts() == frozenset({"sakai", "item-box"})
    path = _sidecar(library, _with_signs(SIGNS))
    assert finding_for("v.mkv", str(path), "de") is None
    assert _clean(path, {0}) == "changed"  # nothing found, so no finding to match


def test_auto_clean_takes_only_what_the_ass_confirms_and_keeps_the_rest(library):
    from services.srt_sign_audit import SignScan, auto_clean

    signs = [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    cues = _dialogue() + signs + [(80_200, 81_800, "Hornbär")]
    video, path = _library_with_ass(library, cues, signs)
    finding = finding_for(str(video), str(path), "de")
    assert finding.confirmed == 2
    scan = SignScan(findings=[finding])
    counts = auto_clean(scan)
    text = path.read_text(encoding="utf-8")
    assert counts == {"cleaned": 1, "cues": 2}
    assert "Sakai" not in text and "Hornbär" in text
    (left,) = scan.findings  # the possible one is still offered, from the new file
    assert [s.text for s in left.signs] == ["Hornbär"] and left.sha256 != finding.sha256
    assert (library / ".sublarr" / "backups" / "Show - S01E06.de.bak.srt").exists()


def test_without_an_ass_the_automatic_mode_removes_nothing(library):
    from services.srt_sign_audit import SignScan, auto_clean

    path = _sidecar(library, _with_signs(SIGNS))
    (library / "Show - S01E06.mkv").write_bytes(b"x")
    finding = finding_for(str(library / "Show - S01E06.mkv"), str(path), "de")
    assert finding.strong == 2 and finding.confirmed == 0
    before = path.read_bytes()
    assert auto_clean(SignScan(findings=[finding])) == {"cues": 0}
    assert path.read_bytes() == before


def test_auto_clean_skips_a_file_that_changed_since_the_scan(library):
    from services.srt_sign_audit import SignScan, auto_clean

    video, path = _library_with_ass(library, _with_signs(SIGNS) and _dialogue() + SIGNS, SIGNS)
    finding = finding_for(str(video), str(path), "de")
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    scan = SignScan(findings=[finding])
    assert auto_clean(scan) == {"changed": 1, "cues": 0}
    assert "Sakai" in path.read_text(encoding="utf-8") and scan.findings == [finding]


def test_the_scan_job_cleans_only_when_the_setting_is_on(library, monkeypatch):
    from config import get_settings
    from services import srt_sign_audit
    from services.audit_jobs import _run_sign_cues

    video, path = _library_with_ass(library, _dialogue() + SIGNS, SIGNS)

    def fake_scan(**_kw):
        scan = srt_sign_audit.SignScan(videos=1, files=1)
        scan.findings.append(finding_for(str(video), str(path), "de"))
        return scan

    monkeypatch.setattr(srt_sign_audit, "scan_sign_cues", fake_scan)
    monkeypatch.setattr(get_settings(), "sign_cue_auto_clean", False, raising=False)
    assert "auto_cleaned" not in _run_sign_cues({}, None, None)
    assert "Sakai" in path.read_text(encoding="utf-8")
    monkeypatch.setattr(get_settings(), "sign_cue_auto_clean", True, raising=False)
    result = _run_sign_cues({}, None, None)
    assert result["auto_cleaned"]["cleaned"] == 1
    assert "Sakai" not in path.read_text(encoding="utf-8")


# --- the fansub's ASS as witness ---------------------------------------------------


def test_an_ass_that_typesets_the_cue_as_a_sign_confirms_it_even_with_one_hint(library):
    cues = _dialogue() + [(10_900, 15_200, "Higa-san")]  # honorific: only possible alone
    video, path = _library_with_ass(library, cues, [(10_900, 15_200, "")])
    assert _found(path.read_text("utf-8"))[0].confidence == "possible"
    (sign,) = finding_for(str(video), str(path), "de").signs
    assert (sign.confidence, sign.confirmed) == ("strong", True) and "ass_sign" in sign.reason


def test_an_ass_that_typesets_the_cue_as_dialogue_demotes_it(library):
    video = library / "Show - S01E06.mkv"
    video.write_bytes(b"x")
    cues = _dialogue() + [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    path = _sidecar(library, _srt(cues))
    spoken = _dialogue() + [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    (library / "Show - S01E06.en.ass").write_text(_ass(spoken, []), "utf-8")
    signs = finding_for(str(video), str(path), "de").signs
    assert {s.confidence for s in signs} == {"possible"}
    assert all("ass_dialogue" in s.reason and not s.confirmed for s in signs)


def test_an_ass_of_another_release_is_no_witness(library):
    signs = [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    video, path = _library_with_ass(library, _dialogue() + signs, signs, shift_ms=20_000)
    finding = finding_for(str(video), str(path), "de")
    assert finding.confirmed == 0  # nothing fits: the heuristic stands alone


def test_a_signs_only_track_of_the_same_video_counts_when_a_full_one_fits(library):
    from services.ass_sign_witness import Witness, _classify

    signs = [(10_000, 16_000, "Sakai"), (50_000, 56_000, "Sakai")]
    full = _classify(_ass(_dialogue(), []))
    only = _classify(_ass([], signs), all_signs=True)
    cues = parse_srt(_srt(_dialogue() + signs))
    witness = Witness([only, full])
    assert witness.fit(cues)
    assert {witness.verdict(c) for c in cues if c.text == "Sakai"} == {"sign"}
    assert not Witness([only]).fit(cues)


def test_the_automatic_mode_is_off_by_default():
    from config_settings import UISettings

    assert UISettings.model_fields["sign_cue_auto_clean"].default is False


def test_the_review_text_lists_each_cue_with_the_speech_under_it(app_ctx, library):
    from unittest.mock import patch

    path = _sidecar(library, _with_signs(SIGNS + [(80_200, 81_800, "Hornbär")]))
    finding = finding_for("v.mkv", str(path), "de")
    state = {"last": {"result": {"findings": [finding.as_dict()]}}, "job": {}}
    client = app_ctx.test_client()
    with patch("services.audit_jobs.sign_cues.state", return_value=state):
        strong = client.get("/api/v1/repair/sign-cues/review").get_data(as_text=True)
        every = client.get("/api/v1/repair/sign-cues/review?confidence=all").get_data(as_text=True)
        bad = client.get("/api/v1/repair/sign-cues/review?confidence=x")
    assert "Show - S01E06.de.srt" in strong and "'Sakai'" in strong and "Hornbär" not in strong
    assert "under: 'Das ist der Satz Nummer" in strong
    assert "Hornbär" in every and bad.status_code == 400


def test_a_word_the_overlapping_line_says_is_only_possible():
    """'Messer' over 'wirf dich ins Messer!' is emphasis or a lyric, not a sign to delete."""
    cues = _dialogue() + [(10_000, 16_000, "Satz"), (50_000, 56_000, "Satz")]
    signs = _found(_srt(cues))
    assert {s.confidence for s in signs} == {"possible"}
    assert all("echoes_speech" in s.reason for s in signs)


def test_a_name_with_an_honorific_is_only_possible():
    cues = _with_signs([(10_000, 16_000, "Higa-san"), (50_000, 56_000, "Higa-san")])
    assert {s.confidence for s in _found(cues)} == {"possible"}


def test_an_ass_drawing_left_in_the_srt_is_removed_and_is_no_speech():
    draw = "m 0 0 l 144 0 l 144 122 l 0 122"
    cues = _dialogue() + [(10_000, 16_000, draw), (10_100, 11_900, "Hornbär")]
    signs = {s.text: s for s in _found(_srt(cues))}
    assert (signs[draw].confidence, signs[draw].reason, signs[draw].confirmed) == (
        "strong",
        "drawing",
        True,
    )
    # the drawing was no speech the label could hide: Hornbär is still over the dialogue line
    assert signs["Hornbär"].confidence == "possible"
    assert "m 0 0" not in signs["Hornbär"].under
    from services.srt_sign_cues import is_drawing

    assert not is_drawing("m 2 Uhr nachts") and not is_drawing("Ich ging l 4 m 4")
