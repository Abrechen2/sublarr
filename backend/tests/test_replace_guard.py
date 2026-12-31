"""Any write over an existing subtitle must not lose its dialogue.

Prod 2026-10/11: AnimeTosho signs tracks (39-46 lines) replaced full English SRTs
(Horimiya S01E04/E07), a 3-event ASS replaced a full ASS (SAO S04E05) and a
machine translation of a signs track replaced a German SRT (Dagashi Kashi S02E02).
The SRT->ASS upgrade step had the check; the other write paths did not.
"""

import os

import pytest

import subtitle_plausibility
from services import suspect_sidecars

pytestmark = pytest.mark.usefixtures("auto_repair_on")

EPISODE_S = 1422.0

_HEAD = """[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ts(seconds: float) -> str:
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def ass(n: int) -> bytes:
    step = 1400.0 / max(n, 1)
    lines = [
        f"Dialogue: 0,{_ts(i * step)},{_ts(i * step + 1.5)},Default,,0,0,0,,Line {i}"
        for i in range(n)
    ]
    return (_HEAD + "\n".join(lines) + "\n").encode()


def srt(n: int) -> bytes:
    blocks = [
        f"{i}\n00:{i // 60:02d}:{i % 60:02d},000 --> 00:{i // 60:02d}:{i % 60:02d},900\nLine {i}\n"
        for i in range(1, n + 1)
    ]
    return "\n".join(blocks).encode()


@pytest.fixture
def video(tmp_path, monkeypatch):
    path = tmp_path / "Show.S01E01.mkv"
    path.write_bytes(b"x")
    monkeypatch.setattr(subtitle_plausibility, "video_duration_s", lambda _p: EPISODE_S)
    return str(path)


def _write(video: str, suffix: str, content: bytes) -> str:
    path = os.path.splitext(video)[0] + suffix
    with open(path, "wb") as fh:
        fh.write(content)
    return path


def test_signs_ass_over_full_srt_of_same_language_is_refused(video):
    _write(video, ".en.srt", srt(300))
    reason = suspect_sidecars.dialogue_loss_against_existing(
        os.path.splitext(video)[0] + ".en.ass", "en", ass(40)
    )
    assert reason and "40" in reason and "300" in reason


def test_ass_over_full_ass_is_refused(video):
    saved = _write(video, ".en.ass", ass(288))
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", ass(3)) is not None


def test_full_replacement_is_allowed(video):
    _write(video, ".en.srt", srt(300))
    saved = os.path.splitext(video)[0] + ".en.ass"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", ass(280)) is None


def test_other_language_is_not_compared(video):
    _write(video, ".de.srt", srt(300))
    saved = os.path.splitext(video)[0] + ".en.ass"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", ass(40)) is None


def test_sparse_existing_sidecar_does_not_protect_itself(video):
    _write(video, ".en.ass", ass(12))
    saved = os.path.splitext(video)[0] + ".en.srt"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", srt(300)) is None


def test_no_existing_subtitle_means_nothing_to_lose(video):
    saved = os.path.splitext(video)[0] + ".en.ass"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", ass(5)) is None


def test_unreadable_new_content_never_blocks(video):
    _write(video, ".en.srt", srt(300))
    saved = os.path.splitext(video)[0] + ".en.ass"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", b"\x00\x01") is None


def _translated(n: int):
    import pysubs2

    return pysubs2.SSAFile.from_string(srt(n).decode(), format_="srt")


def test_translation_over_full_subtitle_of_same_language_is_refused(app_ctx, video):
    from translator._helpers import TranslatedOutputRejectedError, save_translated_output

    target = _write(video, ".de.srt", srt(300))
    with pytest.raises(TranslatedOutputRejectedError, match="dialogue lines"):
        save_translated_output(_translated(20), target, "srt")
    assert open(target, "rb").read() == srt(300), "the full subtitle stays"


def test_translation_over_full_srt_into_ass_sibling_is_refused(app_ctx, video):
    from translator._helpers import TranslatedOutputRejectedError, save_translated_output

    _write(video, ".de.srt", srt(300))
    target = os.path.splitext(video)[0] + ".de.ass"
    with pytest.raises(TranslatedOutputRejectedError, match="dialogue lines"):
        save_translated_output(_translated(20), target, "ass")
    assert not os.path.exists(target)


def test_full_translation_replaces_the_previous_one(app_ctx, video):
    from translator._helpers import save_translated_output

    target = _write(video, ".de.srt", srt(300))
    save_translated_output(_translated(290), target, "srt")
    assert b"Line 290" in open(target, "rb").read()


def test_dialogue_loss_guard_includes_uppercase_accessible_variants(video):
    _write(video, ".ENG.SDH.SRT", srt(300))
    saved = os.path.splitext(video)[0] + ".en.ass"
    assert suspect_sidecars.dialogue_loss_against_existing(saved, "en", ass(3))
