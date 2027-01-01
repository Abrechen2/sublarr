"""Translating a chosen sidecar changes only the language in its name.

VM test of 2.1.1-rc.3: ``.en.forced.srt`` became ``.en.forced.de.srt``, which no
subtitle list reads as the German forced track.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.sidecar_samples import ass, srt
from translator.core import translate_file


@pytest.fixture
def video(app_ctx, tmp_path):
    path = tmp_path / "Show.S01E01.mkv"
    path.write_bytes(b"video")

    def answer(lines, *_args, **_kwargs):
        return SimpleNamespace(
            lines=[f"Übersetzt {i}" for i in range(len(lines))],
            scores=[],
            warnings=[],
            kept=[],
            valid=True,
            threshold=50,
            backend_name="fake",
        )

    with (
        patch("translator.srt_flow.translate_and_review", side_effect=answer),
        patch("translator.ass_flow.translate_and_review", side_effect=answer),
        patch("subtitle_plausibility.video_duration_s", return_value=1440.0),
        patch("translator.get_media_streams", return_value={"streams": []}),
        patch(
            "translator.select_best_subtitle_stream",
            return_value={"format": "srt", "language": "en", "sub_index": 0},
        ),
        patch(
            "translator.extract_subtitle_stream",
            side_effect=lambda src, _stream, dst: open(dst, "w").write(open(src).read()),
        ),
    ):
        yield path


def _names(video):
    return sorted(p.name for p in video.parent.iterdir() if ".de." in p.name)


@pytest.mark.parametrize("kind", ["", ".forced", ".hi", ".sdh", ".sdh.forced"])
def test_translation_keeps_the_kind_of_the_source_file(video, kind):
    source = video.with_name(f"Show.S01E01.en{kind}.srt")
    # A forced track is short on purpose; the others must look like full dialogue.
    source.write_text(srt(5 if "forced" in kind else 400, "world"), encoding="utf-8")

    result = translate_file(str(source), target_language="de")

    assert result["success"], result["error"]
    assert result["output_path"] == str(video.with_name(f"Show.S01E01.de{kind}.srt"))
    assert _names(video) == [f"Show.S01E01.de{kind}.srt"]


def test_ass_source_keeps_its_kind_too(video):
    source = video.with_name("Show.S01E01.en.forced.ass")
    source.write_text(ass(5), encoding="utf-8")

    result = translate_file(str(source), target_language="de")

    assert result["output_path"] == str(video.with_name("Show.S01E01.de.forced.ass"))


@pytest.mark.parametrize("existing", ["de.forced.srt", "ger.forced.srt", "de.forced.ass"])
def test_existing_target_of_the_same_kind_is_not_overwritten(video, existing):
    source = video.with_name("Show.S01E01.en.forced.srt")
    source.write_text(srt(5, "world"), encoding="utf-8")
    target = video.with_name(f"Show.S01E01.{existing}")
    target.write_text("by hand", encoding="utf-8")
    before = sorted(video.parent.iterdir())

    result = translate_file(str(source), target_language="de")

    assert result["stats"].get("skipped")
    assert target.read_text(encoding="utf-8") == "by hand"
    assert sorted(video.parent.iterdir()) == before


def test_full_target_does_not_stop_the_forced_translation(video):
    video.with_name("Show.S01E01.de.srt").write_text(srt(5), encoding="utf-8")
    source = video.with_name("Show.S01E01.en.forced.srt")
    source.write_text(srt(5, "world"), encoding="utf-8")

    result = translate_file(str(source), target_language="de")

    assert result["output_path"].endswith(".de.forced.srt")


def test_forced_run_backs_the_old_target_up(video):
    source = video.with_name("Show.S01E01.en.hi.srt")
    source.write_text(srt(400, "world"), encoding="utf-8")
    target = video.with_name("Show.S01E01.de.hi.srt")
    target.write_text(srt(400, "alt"), encoding="utf-8")

    with patch(
        "services.subtitle_versions.backup_before_change",
        side_effect=lambda p: _copy(p, video.parent / "old.copy"),
    ) as backup:
        result = translate_file(str(source), target_language="de", force=True)

    assert result["output_path"] == str(target)
    assert "Übersetzt" in target.read_text(encoding="utf-8")
    backup.assert_called_once_with(str(target))


def _copy(src, dst):
    import shutil

    return shutil.copyfile(src, dst)


def test_subtitle_already_in_the_target_language_is_refused(video):
    source = video.with_name("Show.S01E01.ger.hi.srt")
    source.write_text(srt(400), encoding="utf-8")

    result = translate_file(str(source), target_language="de")

    assert not result["success"]
    assert _names(video) == []


def test_video_whose_name_ends_in_a_language_code(video):
    film = video.with_name("Film.It.mkv")
    film.write_bytes(b"video")
    source = video.with_name("Film.It.en.hi.srt")
    source.write_text(srt(400, "world"), encoding="utf-8")

    result = translate_file(str(source), target_language="de")

    assert result["output_path"] == str(video.with_name("Film.It.de.hi.srt"))
