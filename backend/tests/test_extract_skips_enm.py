"""MTBB's "English (Honorifics)" track is tagged `enm` and is not extracted (#138)."""

from services.embedded_extractor import collect_subtitle_streams


def _stream(index, language):
    return {
        "index": index,
        "codec_type": "subtitle",
        "codec_name": "ass",
        "tags": {"language": language},
    }


def test_enm_track_is_left_in_the_container():
    streams = collect_subtitle_streams({"streams": [_stream(2, "eng"), _stream(3, "enm")]})

    assert [(s["language"], s["sub_index"]) for s in streams] == [("eng", 0)]
