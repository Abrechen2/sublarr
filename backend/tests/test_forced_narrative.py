"""A ForcedNarrative track is neither a translation source nor the main sidecar (#147)."""

import pytest

from ass_probe import select_best_subtitle_stream
from forced_detection import classify_result_kind, classify_track_label


def _stream(index, title, language="ger", codec="subrip", forced=0):
    return {
        "index": index,
        "codec_type": "subtitle",
        "codec_name": codec,
        "tags": {"language": language, "title": title},
        "disposition": {"forced": forced},
    }


@pytest.mark.parametrize(
    "label", ["German [ForcedNarrative]", "ForcedNarrative", "Forced Narrative"]
)
def test_forced_narrative_label_is_forced(label):
    assert classify_track_label(label)[0] == "forced"


def test_forced_narrative_file_name_is_forced():
    assert classify_result_kind("Show - 01 [ForcedNarrative].srt")[0] == "forced"


@pytest.mark.parametrize(
    "forced_track",
    [_stream(3, "German [ForcedNarrative]"), _stream(3, "German", forced=1)],
)
def test_full_track_is_the_translation_source(forced_track):
    probe = {"streams": [forced_track, _stream(4, "Deutsch")]}
    assert select_best_subtitle_stream(probe)["stream_index"] == 4


def test_lone_forced_track_is_no_translation_source():
    probe = {"streams": [_stream(3, "German [ForcedNarrative]", codec="ass")]}
    assert select_best_subtitle_stream(probe) is None


def test_wrongly_flagged_dialogue_track_stays_a_source():
    probe = {"streams": [_stream(3, "Full Dialogue", forced=1)]}
    assert select_best_subtitle_stream(probe)["stream_index"] == 3


def test_full_track_takes_the_sidecar_name_before_the_forced_one(tmp_path, monkeypatch):
    import ass_utils
    from services import embedded_extractor as ex

    extracted_streams = []

    def fake_extract(_video, stream_info, out):
        extracted_streams.append(stream_info["stream_index"])
        with open(out, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:01,000 --> 00:00:02,000\nx\n")

    monkeypatch.setattr(ass_utils, "extract_subtitle_stream", fake_extract)
    monkeypatch.setattr(ex, "_sidecar_matches_tag", lambda *a: True)
    monkeypatch.setattr(ex, "_sparse_full_track", lambda *a: None)
    monkeypatch.setattr(ex, "_record_extraction", lambda *a: None)

    streams = ex.collect_subtitle_streams(
        {"streams": [_stream(3, "German [ForcedNarrative]"), _stream(4, "Deutsch")]}
    )
    ex.extract_streams(str(tmp_path / "video.mkv"), streams)

    assert extracted_streams == [4]


def test_forced_narrative_release_is_a_partial_release():
    from subtitle_plausibility import _PARTIAL_RELEASE

    assert _PARTIAL_RELEASE.search("Show.S01E01.ForcedNarrative.de.srt")
