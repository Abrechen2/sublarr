"""Extraction may only strip indices from the file they were probed on."""

from pathlib import Path
from unittest.mock import patch

import pytest

import remux
from services import embedded_extractor as extractor


def _probe(lang="jpn", index=2):
    return {
        "streams": [
            {
                "index": index,
                "codec_type": "subtitle",
                "codec_name": "ass",
                "tags": {"language": lang},
                "disposition": {},
            }
        ]
    }


def _replace(video):
    replacement = video.with_suffix(".new")
    replacement.write_bytes(b"new")
    replacement.replace(video)


def test_removal_reprobes_instead_of_trusting_stale_batch_indices(tmp_path):
    video = tmp_path / "test.mkv"
    video.write_bytes(b"one")
    identity = remux.file_identity(str(video))
    with (
        patch("ass_utils.run_ffprobe", return_value=_probe("jpn", 4)) as probe,
        patch.object(extractor, "remove_subtitle_streams", return_value=None) as strip,
    ):
        extractor.extract_and_cleanup(
            str(video), _probe("jpn", 2), {"de"}, remove_from_container=True
        )
    probe.assert_called_once_with(str(video), use_cache=False)
    strip.assert_called_once()
    assert strip.call_args.kwargs["streams"] == [(4, 0)]
    assert strip.call_args.kwargs["expected_identity"] == identity


def test_replacement_during_probe_stops_before_writing_sidecars(tmp_path):
    video = tmp_path / "test.mkv"
    video.write_bytes(b"old")

    def replace(*args, **kwargs):
        _replace(video)
        return _probe()

    with (
        patch("remux.get_media_streams", side_effect=replace),
        patch.object(extractor, "extract_streams") as write,
        patch.object(extractor, "remove_subtitle_streams") as strip,
        pytest.raises(remux.RemuxError, match="changed during subtitle probe"),
    ):
        extractor.extract_and_cleanup(str(video), None, {"de"}, remove_from_container=True)
    write.assert_not_called()
    strip.assert_not_called()
    assert video.read_bytes() == b"new"


def test_replacement_during_extraction_skips_removal_and_sidecar_cleanup(tmp_path):
    video = tmp_path / "test.mkv"
    video.write_bytes(b"old")

    def replace(*args, **kwargs):
        _replace(video)
        return True, [], []

    with (
        patch("remux.get_media_streams", return_value=_probe()),
        patch.object(extractor, "extract_streams", side_effect=replace),
        patch.object(extractor, "remove_subtitle_streams") as strip,
        patch.object(extractor, "trash_unwanted_sidecars") as trash,
        pytest.raises(remux.RemuxError, match="changed during subtitle extraction"),
    ):
        extractor.extract_and_cleanup(str(video), None, {"de"}, remove_from_container=True)
    strip.assert_not_called()
    trash.assert_not_called()
    assert video.read_bytes() == b"new"


def test_batch_extract_forwards_original_identity_to_remux(client, tmp_path):
    video = tmp_path / "test.mkv"
    video.write_bytes(b"old")
    initial = remux.file_identity(str(video))

    def extract(path, stream, destination):
        Path(destination).write_text("a subtitle with enough content")
        _replace(video)

    with (
        patch("sonarr_client.get_sonarr_client") as sonarr,
        patch("routes.tracks.map_path", side_effect=lambda p: p),
        patch("remux.get_media_streams", return_value=_probe()) as probe,
        patch("routes.tracks.extract_subtitle_stream", side_effect=extract),
        patch(
            "routes.tracks.remove_subtitle_streams", wraps=remux.remove_subtitle_streams
        ) as strip,
        patch("remux._detect_backend") as backend,
        patch("routes.tracks.record_action") as action,
        patch("routes.tracks.emit_event"),
        patch("routes.tracks.submit_background") as submit,
    ):
        sonarr.return_value.get_episode_files_by_series.return_value = {1: {"path": str(video)}}
        assert client.post("/api/v1/library/series/1/batch-extract-tracks").status_code == 202
        fn, app = submit.call_args.args[:2]
        fn(app)
    probe.assert_called_once_with(str(video), use_cache=False)
    strip.assert_called_once_with(str(video), [(2, 0)], expected_identity=initial)
    backend.assert_not_called()
    assert action.call_args.kwargs["params"]["stripped"] is False
    assert remux.file_identity(str(video)) != initial
    assert video.read_bytes() == b"new"
