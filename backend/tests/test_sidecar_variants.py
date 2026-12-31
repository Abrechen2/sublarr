"""Language occupancy, main-track provenance and subtitle types are different questions."""

from unittest.mock import patch

import pytest

from services.sidecar_move import has_sidecar
from subtitle_filename import active_path_for_bak, bak_path_for
from translator.output_paths import detect_existing_target_for_lang, find_existing_target_file

SRT = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
ASS = "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hallo\n"


@pytest.mark.parametrize(
    ("suffix", "language", "occupied"),
    [
        ("de.SRT", "de", True),
        ("de.sdh.srt", "de", True),
        ("GER.CC.SSA", "deu", True),
        ("german.hi.SRT", "de", True),
        ("de-DE.forced.HI.VTT", "de", True),
        ("de.signs.ASS", "de", True),
        ("pt-BR.SRT", "pt", True),
        ("zh-Hans.ASS", "zhs", True),
        ("zh-Hant.ASS", "zh-hans", False),
        ("hi.SRT", "hi", True),
        ("en.hi.srt", "hi", False),
        ("en.srt", "de", False),
        ("extra.de.srt", "de", False),
        ("de.hi.BAK.srt", "de", False),
        ("de.srt.bak", "de", False),
        ("de.srt.quality.json", "de", False),
        ("de-en.combined.srt", "de", False),
    ],
)
def test_language_occupancy_uses_the_parsed_stem_and_all_active_variants(
    tmp_path, suffix, language, occupied
):
    video = tmp_path / "Show [1080p].S01E06.mkv"
    video.with_suffix("." + suffix).touch()
    assert has_sidecar(str(video), language) is occupied


def test_move_counts_broken_links_and_case_variants_as_occupied(tmp_path):
    (tmp_path / "FILM.Ger.SrT").symlink_to(tmp_path / "gone")
    assert has_sidecar(str(tmp_path / "Film.mkv"), "de")


def test_failure_to_list_destination_must_not_look_empty(tmp_path):
    with patch("os.scandir", side_effect=PermissionError):
        assert has_sidecar(str(tmp_path / "Film.mkv"), "de")


@pytest.mark.parametrize("suffix", ["DEU.SRT", "GER.HI.ASS", "de-DE.SDH.CC.SRT"])
def test_backup_roundtrips_original_case_and_modifier_order(tmp_path, suffix):
    active = str(tmp_path / f"Show.bak.S01E05.{suffix}")
    assert active_path_for_bak(bak_path_for(active)) == active


@pytest.mark.parametrize(
    ("suffix", "full", "forced"),
    [
        ("DEU.SRT", "srt", None),
        ("de.sDh.srt", "srt", None),
        ("de-DE.Hi.SSA", "ass", None),
        ("ger.CC.VTT", "srt", None),
        ("de.FORCED.HI.ASS", None, "ass"),
        ("ger.signs.SRT", None, "srt"),
        ("de.BAK.ass", None, None),
        ("extra.de.srt", None, None),
        ("de-en.combined.srt", None, None),
    ],
)
def test_scanner_keeps_partial_and_full_tracks_separate(tmp_path, suffix, full, forced):
    video = tmp_path / "Show [Test].mkv"
    video.with_suffix("." + suffix).write_text(
        ASS if suffix.lower().endswith(("ass", "ssa")) else SRT
    )
    assert detect_existing_target_for_lang(str(video), "de") == full
    assert detect_existing_target_for_lang(str(video), "de", subtitle_type="forced") == forced


def test_main_file_lookup_preserves_case_and_never_adopts_an_alternate_track(tmp_path):
    video = str(tmp_path / "Film.mkv")
    for ending in ("de.SDH.SRT", "de.forced.SRT", "de.bak.srt", "extra.de.SRT"):
        (tmp_path / ("Film." + ending)).write_text(SRT)
    assert find_existing_target_file(video, "de", "srt") is None
    alias = tmp_path / "Film.GER.SrT"
    alias.write_text(SRT)
    assert find_existing_target_file(video, "de", "srt") == str(alias)
    canonical = tmp_path / "Film.de.srt"
    canonical.write_text(SRT)
    assert find_existing_target_file(video, "de", "srt") == str(canonical)


def test_companion_lookup_respects_video_extension_case_and_rejects_ambiguity(tmp_path):
    from providers.download_manager import _video_for_sidecar
    from services.foreign_tracks.sidecars import _identify

    video = tmp_path / "Film.MKV"
    video.touch()
    sidecar = video.with_suffix(".GER.SRT")
    sidecar.write_text(SRT)
    assert _video_for_sidecar(str(sidecar)) == str(video)
    assert _identify(str(sidecar)) == (str(video), "de", "srt")
    video.with_suffix(".mp4").touch()
    assert _video_for_sidecar(str(sidecar)) is None
    assert _identify(str(sidecar)) is None


@pytest.mark.parametrize("ext", ["VTT", "SSA"])
def test_audit_can_validate_the_companion_of_other_recognized_formats(tmp_path, ext):
    from services.foreign_tracks.sidecars import _identify

    video = tmp_path / "Film.mkv"
    video.touch()
    sidecar = video.with_suffix(".GER." + ext)
    sidecar.touch()
    assert _identify(str(sidecar)) == (str(video), "de", ext.lower())


def test_sweep_recognizes_full_sdh_alternate_instead_of_planning_a_duplicate(tmp_path):
    from services.embedded_sweep import _sidecar_for

    video = tmp_path / "Film.mkv"
    target = video.with_suffix(".DEU.sDh.SRT")
    target.write_text(SRT)
    assert _sidecar_for(str(video), "de", "srt") == str(target)


def test_batch_probe_records_the_sdh_variant_as_found(tmp_path):
    from unittest.mock import patch

    from routes.wanted.batch_probe import _update_item_db_state

    video = tmp_path / "Show.mkv"
    video.with_suffix(".GER.SDH.SRT").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello!\n")
    with (
        patch("db.wanted.update_existing_sub") as update,
        patch("routes.wanted.batch_probe._bump_probe_state_counter") as bump,
    ):
        _update_item_db_state(1, str(video), "de")
        update.assert_called_once_with(1, "srt")
        bump.assert_called_once_with("found")


@pytest.mark.parametrize("suffix", ["de.sdh.srt", "GER.HI.SRT", "de-DE.CC.SrT", "DE.VTT"])
@pytest.mark.parametrize("consumer", ["arr", "standalone", "cleanup", "search"])
def test_full_alternate_is_not_a_gap_with_ass_upgrades_enabled(
    app_ctx, tmp_path, monkeypatch, suffix, consumer
):
    from config import get_settings
    from db.wanted import get_wanted_items_by_path, upsert_wanted_item
    from services.wanted_item_scanner import _check_language_for_item
    from services.wanted_scanner_core import WantedScanner
    from standalone.scanner import StandaloneScanner
    from wanted_search.process import _check_existing_sidecar

    settings = get_settings()
    monkeypatch.setattr(settings, "upgrade_enabled", True)
    video = tmp_path / "Test.mkv"
    video.touch()
    video.with_suffix("." + suffix).write_text(SRT)
    path = str(video)
    assert detect_existing_target_for_lang(path, "de") == "srt"
    if consumer == "arr":
        assert _check_language_for_item(path, "de", None, settings) is None
    elif consumer == "standalone":
        assert StandaloneScanner()._language_satisfied(path, "de", "srt")
    else:
        upsert_wanted_item(
            item_type="movie",
            file_path=path,
            title="Test",
            target_language="de",
            missing_languages=["de"],
        )
        item = get_wanted_items_by_path(path)[0]
        if consumer == "cleanup":
            assert WantedScanner.__new__(WantedScanner)._cleanup(set()) == 1
        else:
            assert _check_existing_sidecar(item, item["id"], "de", settings) is not None
