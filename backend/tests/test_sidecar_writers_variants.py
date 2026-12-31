"""Look up existing spellings before extracting or translating sidecars."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.embedded_extractor import extract_streams
from translator.target_guard import protect_target

SRT = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
ASS = "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hallo\n"
STREAM = {"language": "ger", "format": "srt", "sub_index": 0, "stream_index": 2}


@pytest.mark.parametrize("suffix", ["de.SRT", "DEU.SrT", "DEU.ASS", "ger.HI.SRT"])
def test_automatic_extraction_reuses_existing_variant_and_keeps_stream(tmp_path, suffix):
    video = tmp_path / "Show.mkv"
    video.touch()
    target = video.with_suffix("." + suffix)
    target.write_text(ASS if suffix.endswith("ASS") else SRT)
    with patch("ass_utils.extract_subtitle_stream") as extract:
        ok, remove, files = extract_streams(str(video), [STREAM])
    extract.assert_not_called()
    assert ok and not remove and files[0]["output_path"] == str(target)


def test_failed_quarantine_cannot_be_followed_by_an_overwrite(tmp_path):
    video = tmp_path / "Show.mkv"
    video.touch()
    target = video.with_suffix(".de.srt")
    target.write_text("existing")
    with (
        patch("services.embedded_extractor._sidecar_matches_tag", return_value=False),
        patch("services.embedded_extractor._trash_path", return_value=False),
        patch("ass_utils.extract_subtitle_stream") as extract,
    ):
        assert extract_streams(str(video), [STREAM]) == (False, [], [])
    extract.assert_not_called()
    assert target.read_text() == "existing"


def test_extraction_never_overwrites_a_sidecar_created_during_ffmpeg(tmp_path, app_ctx):
    from ass_probe import extract_subtitle_stream

    video = tmp_path / "Show.mkv"
    video.touch()
    target = video.with_suffix(".de.srt")

    def ffmpeg(args, **kwargs):
        Path(args[-1]).write_text(SRT)
        target.write_text("another writer")
        return SimpleNamespace(returncode=0)

    with patch("ass_probe.subprocess.run", side_effect=ffmpeg), pytest.raises(FileExistsError):
        extract_subtitle_stream(str(video), STREAM, str(target))
    assert target.read_text() == "another writer"


def test_extract_track_refuses_existing_alias(client, tmp_path):
    from routes.tracks import _existing_track_sidecar

    video = tmp_path / "Show.mkv"
    video.touch()
    target = video.with_suffix(".DEU.SRT")
    target.write_text(SRT)
    streams = [
        {
            "index": 1,
            "codec_type": "subtitle",
            "codec_name": "subrip",
            "tags": {"language": "ger"},
            "disposition": {},
        }
    ]
    with (
        patch("routes.tracks._get_video_path", return_value=str(video)),
        patch("routes.tracks.get_media_streams", return_value={"streams": streams}),
        patch("routes.tracks.extract_subtitle_stream") as extract,
    ):
        response = client.post("/api/v1/library/episodes/1/tracks/1/extract", json={})
    assert response.status_code == 409
    extract.assert_not_called()
    assert _existing_track_sidecar(str(video), "ger", "srt") == str(target)


@pytest.mark.parametrize("suffix", ["DEU.SRT", "de.HI.ass", "de-AT.vtt", "DE.ssa"])
def test_translation_guard_detects_new_spelling_after_start(tmp_path, suffix):
    video = tmp_path / "Show.mkv"
    video.touch()
    with protect_target(str(video), "de") as guard:
        assert not guard.conflict()
        video.with_suffix("." + suffix).touch()
        assert guard.conflict()


def test_machine_translation_lookup_handles_case_and_keeps_alternate_tracks(tmp_path):
    from services.mt_sidecars import machine_translation_paths, target_sidecars

    video = tmp_path / "Show.mkv"
    target = video.with_suffix(".DEU.SRT")
    target.write_text(SRT)
    video.with_suffix(".DE.forced.SRT").touch()
    item = {"file_path": str(video), "target_language": "de"}
    assert target_sidecars(item) == {str(target)}
    with patch("db.providers.get_machine_translation_sidecars", return_value=[("de", "srt")]):
        assert str(target) in machine_translation_paths(str(video))


def test_external_source_uses_actual_spelling_and_ignores_backups_and_other_cuts(tmp_path):
    from translator._helpers import find_external_source_sub, find_source_subs

    video = tmp_path / "Show [Test].mkv"
    target = video.with_suffix(".EN.SRT")
    target.write_text(SRT)
    video.with_suffix(".en.bak.srt").touch()
    video.with_suffix(".en.extended.srt").touch()
    settings = SimpleNamespace(
        source_language="en", target_language="de", get_source_patterns=lambda fmt: [".en." + fmt]
    )
    with (
        patch("translator._helpers.get_settings", return_value=settings),
        patch("services.mt_sidecars.machine_translation_paths", return_value=set()),
    ):
        assert find_source_subs(str(video)) == [(str(target), "en")]
        assert find_external_source_sub(str(video)) == str(target)


def test_retirement_keeps_actual_case_without_claiming_an_alias(tmp_path):
    from services.mt_sidecars import mt_sidecar_paths

    video = tmp_path / "Show.mkv"
    upper = video.with_suffix(".EN.SRT")
    upper.write_text(SRT)
    video.with_suffix(".ENG.srt").write_bytes(b"other")
    item = {"file_path": str(video), "target_language": "en"}
    with patch("db.providers.get_machine_translation_formats", return_value=["srt"]):
        assert mt_sidecar_paths(item, None) == [str(upper)]


@pytest.mark.parametrize("suffix", ["DEU.SDH.SRT", "de.HI.SSA", "ger.CC.VTT"])
def test_wanted_fallback_does_not_translate_next_to_real_alternates(tmp_path, suffix):
    from wanted_search.process import _target_subtitle_on_disk

    video = tmp_path / "Show.mkv"
    video.with_suffix(".GER.FORCED.SRT").write_text(SRT)
    ctx = {"file_path": str(video), "item_lang": "de"}
    assert _target_subtitle_on_disk(ctx) is None
    target = video.with_suffix("." + suffix)
    target.write_text(ASS if suffix.endswith("SSA") else SRT)
    assert _target_subtitle_on_disk(ctx) == str(target)


@pytest.mark.parametrize("recorded, spelling", [("en", "EN.SRT"), ("eng", "eng.srt")])
def test_one_mt_row_does_not_hide_genuine_aliases_or_alternates(tmp_path, recorded, spelling):
    from services.mt_sidecars import machine_translation_paths
    from translator._helpers import find_source_subs

    video = tmp_path / "Show.mkv"
    translated = video.with_suffix("." + spelling)
    translated.write_text(SRT)
    alias = video.with_suffix(".eng.srt" if recorded == "en" else ".en.srt")
    hi = video.with_suffix(".en.HI.SRT")
    for path in (alias, hi):
        path.write_text(SRT)
    settings = SimpleNamespace(source_language="en", target_language="de")
    with (
        patch("translator._helpers.get_settings", return_value=settings),
        patch("db.providers.get_machine_translation_sidecars", return_value=[(recorded, "srt")]),
    ):
        assert machine_translation_paths(str(video)) == {str(translated)}
        assert find_source_subs(str(video)) == [(str(alias), "en"), (str(hi), "en")]


def test_single_mt_alias_fallback_only_considers_main_tracks(tmp_path):
    from services.mt_sidecars import machine_translation_paths

    video = tmp_path / "Show.mkv"
    translated = video.with_suffix(".ENG.SRT")
    video.with_suffix(".EN.SDH.SRT").write_text(SRT)
    with patch("db.providers.get_machine_translation_sidecars", return_value=[("en", "srt")]):
        assert machine_translation_paths(str(video)) == set()
        translated.write_text(SRT)
        assert machine_translation_paths(str(video)) == {str(translated)}
