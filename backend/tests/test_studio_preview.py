"""Contract tests for the offline probe. No model or media server needed."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from services import studio_preview as studio
from whisper.base import TranscriptionResult, WhisperBackend


@pytest.mark.parametrize("fail", [False, True])
def test_selection_is_temporary_and_does_not_replace_sidecars(tmp_path, monkeypatch, fail):
    video = tmp_path / "episode.mkv"
    video.write_bytes(b"movie")
    sidecar = tmp_path / "episode.ja.srt"
    sidecar.write_bytes(b"original")
    extract = Mock()
    monkeypatch.setattr(studio, "extract_audio_window_to_wav", extract)
    backend = Mock(spec=WhisperBackend)
    draft = TranscriptionResult(srt_content="draft")
    backend.transcribe.return_value = draft
    options = dict(audio_index=1, language="ja", start_ms=1250, end_ms=6250, backend=backend)
    if fail:
        backend.transcribe.side_effect = RuntimeError("unavailable")
        with pytest.raises(RuntimeError, match="unavailable"):
            studio.transcribe_selection(video, **options)
    else:
        assert studio.transcribe_selection(video, **options) is draft
    wav = extract.call_args.args[2]
    extract.assert_called_once_with(str(video), 1, wav, 1.25, 5.0, studio_video=True)
    backend.transcribe.assert_called_once_with(wav, "ja", task="transcribe")
    assert not Path(wav).parent.exists()
    assert sidecar.read_bytes() == b"original"
    assert video.read_bytes() == b"movie"
    assert set(tmp_path.iterdir()) == {video, sidecar}


@pytest.mark.parametrize(
    "track,start,end,language",
    [(-1, 0, 500, "ja"), (1, -1, 500, "ja"), (0, 200, 299, "ja"), (1, 0, 500, " ")],
)
def test_invalid_selection_fails_before_extraction(track, start, end, language):
    with pytest.raises(ValueError):
        studio.transcribe_selection(
            Path("unused"),
            audio_index=track,
            language=language,
            start_ms=start,
            end_ms=end,
            backend=Mock(),
        )


@pytest.mark.parametrize(
    "audio,sub,duration", [(-1, 0, 1000), (0, -1, 1000), (0, 0, 99), (0, 0, 10001)]
)
def test_preview_is_bounded(audio, sub, duration):
    with pytest.raises(ValueError):
        studio.reference_clip(
            Path("unused"), audio_index=audio, ass_index=sub, duration_ms=duration
        )


def test_preview_keeps_source_path_out_of_filter_and_discards_output(tmp_path, monkeypatch):
    video = tmp_path / "an episode's [cut], 1.mkv"
    video.touch()
    paths = []

    def render(args, *, cwd, check, timeout, capture_output):
        assert str(video) not in " ".join(args)
        assert "0:a:1" in args
        assert "subtitles=clip.mkv:si=2," in args[args.index("-vf") + 1]
        assert check and timeout and capture_output
        assert (Path(cwd) / "clip.mkv").resolve() == video
        paths.append(Path(cwd))
        (Path(cwd) / args[-1]).write_bytes(b"preview")

    monkeypatch.setattr(studio, "run", render)
    assert studio.reference_clip(video, audio_index=1, ass_index=2, duration_ms=500) == b"preview"
    assert video.exists() and not paths[0].exists()
