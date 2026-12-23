"""Regression coverage for #267. Exercise real serialization and config persistence."""

from unittest.mock import patch

import pysubs2
import pytest

from config_settings import UISettings
from translator.translation_output import write_translation
from wanted_search.process import _translate_downloaded_source


@pytest.mark.parametrize("source", ["ass", "srt"])
@pytest.mark.parametrize("requested", ["auto", "srt", "ass"])
@pytest.mark.parametrize("keep", [True, False])
def test_output_format_and_style(tmp_path, source, requested, keep):
    subs = pysubs2.SSAFile()
    subs.styles["Default"].fontname = "Original"
    subs.styles["Default"].marginv = 42
    text = "مرحبا Привет こんにちは"
    prefix = r"{\pos(60,80)}" if source == "ass" else ""
    subs.append(pysubs2.SSAEvent(start=1230, end=4560, text=prefix + text))
    settings = UISettings(
        translation_output_format=requested,
        translation_ass_font="Example",
        translation_ass_outline_color="#123456",
        translation_ass_shadow_color="#654321",
        translation_ass_margin=27,
        translation_ass_keep_styles=keep,
        translation_ass_size=34,
        translation_ass_outline=0,
        translation_ass_shadow=0.5,
        translation_ass_color="#1234AB",
    )
    path, fmt = write_translation(subs, str(tmp_path / f"movie.de.{source}"), source, settings)
    assert fmt == (source if requested == "auto" else requested)
    assert list(tmp_path.iterdir()) == [tmp_path / f"movie.de.{fmt}"]
    result = pysubs2.load(path)
    assert result.format == fmt
    assert (result[0].start, result[0].end) == (1230, 4560)
    assert result[0].plaintext == text
    if fmt == "ass":
        style = result.styles["Default"]
        if source == "ass":
            assert style.marginv == (42 if keep else 27)
            assert result[0].text.startswith(prefix)
        if source == "ass" and keep:
            assert style.fontname == "Original"
        else:
            assert style.fontname == "Example"
            assert style.marginv == 27
            assert style.outlinecolor == pysubs2.Color(18, 52, 86)
            assert style.backcolor == pysubs2.Color(101, 67, 33)
            assert style.primarycolor == pysubs2.Color(18, 52, 171)
            assert (style.fontsize, style.outline, style.shadow) == (34, 0, 0.5)
    else:
        assert "pos(" not in result[0].text


@pytest.mark.parametrize("ext", ["srt", "ass", "SSA"])
def test_wanted_dispatches_on_saved_extension(ext):
    with (
        patch("translator._translate_external_ass") as ass,
        patch("translator.translate_srt_from_file") as srt,
    ):
        _translate_downloaded_source("movie.mkv", f"movie.en.{ext}", "de", None, "en")
    assert srt.called == (ext == "srt")
    assert ass.called == (ext != "srt")


def test_config_round_trip(client):
    payload = {
        "translation_output_format": "ass",
        "translation_ass_keep_styles": False,
        "translation_ass_size": 24,
        "translation_ass_outline": 0.5,
        "translation_ass_shadow": 0,
        "translation_ass_margin": 0,
        "translation_ass_shadow_color": "#aabbcc",
        "translation_ass_outline_color": "#123456",
        "translation_ass_color": "#aabbcc",
        "translation_ass_font": "Noto Sans",
    }
    response = client.put("/api/v1/config", json=payload)
    assert response.status_code == 200, response.data
    config = client.get("/api/v1/config").get_json()
    for key, value in payload.items():
        assert config[key] == value
    for key, invalid in {
        "translation_ass_font": "bad,style",
        "translation_ass_size": 0,
        "translation_output_format": "vtt",
        "translation_ass_color": "red",
    }.items():
        assert client.put("/api/v1/config", json={key: invalid}).status_code == 400
