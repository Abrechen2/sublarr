from pathlib import Path

import pytest

from config_language_data import SUPPORTED_LANGUAGES
from services.studio_export import target_for
from subtitle_filename import parse_subtitle_filename
from subtitle_script import script_mismatch
from subtitle_tags import valid_tag


@pytest.mark.parametrize("role", ["dialog", "forced", "sign", "song", "sdh"])
def test_studio_tags_roundtrip(role):
    for code in [item["code"] for item in SUPPORTED_LANGUAGES] + [
        "sr-Cyrl",
        "zh-Hant-TW",
        "de-AT",
        "es-419",
        "pt-BR",
        "az-Arab",
    ]:
        path = target_for(Path("Episode.mkv"), code, role, "ass")
        parsed = parse_subtitle_filename(str(path))
        assert parsed and parsed.language == code.lower(), path
        if role != "dialog":
            assert role in parsed.modifiers


def test_hi_ambiguous():
    assert parse_subtitle_filename("Show.hi.ass").language == "hi"
    assert parse_subtitle_filename("Show.en.hi.srt").language == "en"
    assert parse_subtitle_filename("Show.hi.sdh.srt").language == "hi"


def test_multiscript():
    assert not script_mismatch("Zdravo svete " * 10, "sr-Latn")
    assert not script_mismatch("Zdravo svete " * 10, "sr")
    assert not script_mismatch("Салом дунё " * 10, "uz")
    assert not script_mismatch("مرحبا بالعالم " * 10, "az-Arab")
    assert script_mismatch("Zdravo svete " * 10, "sr-Cyrl")
    assert script_mismatch("مرحبا بالعالم " * 10, "ru")


@pytest.mark.parametrize(
    "value",
    [
        "abc/def",
        "x",
        "../hi",
        "en\n",
        "en--uk",
        "a_b",
        "ar.123",
        "en-../",
        "ar -de",
        "еn",
        "en-١٢٣",
        None,
        [],
        42,
    ],
)
def test_bad_language(value):
    assert not valid_tag(value)


def test_studio_alignment_uses_timing_and_selected_track(monkeypatch):
    from types import SimpleNamespace

    from services import studio_sync, sync_preview

    files = []

    def mock_run(cmd, timeout):
        assert cmd[cmd.index("--reference-stream") + 1] == "0:a:2"
        file = Path(cmd[cmd.index("-i") + 1])
        files.append(file)
        assert file.read_text().count("Speech") == 6
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(sync_preview, "_locked_subprocess", mock_run)
    monkeypatch.setattr(sync_preview, "_parse_ffsubsync_shift", lambda _: 400)
    rows = [[i * 2000, i * 2000 + 1000] for i in range(6)]
    assert studio_sync.estimate(Path("/media/video.mkv"), 2, rows, 1000) == 400
    assert not files[0].exists()
    with pytest.raises(RuntimeError):
        studio_sync.estimate(Path("/media/video.mkv"), 2, rows, 100)
    with pytest.raises(ValueError):
        studio_sync.estimate(Path("/media/video.mkv"), 2, rows + [[1, True]], 1000)
