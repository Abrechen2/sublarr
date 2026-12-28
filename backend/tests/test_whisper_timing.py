"""Whisper opt-in, track identity and optional local timing. No model or network."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from services import studio_models, studio_preview
from whisper import audio
from whisper.base import TranscriptionResult
from whisper.faster_whisper_backend import FasterWhisperBackend
from whisper.queue import WhisperJob, WhisperQueue


def test_studio_obeys_whisper_switch(monkeypatch):
    monkeypatch.setattr("translator._helpers._is_whisper_enabled", lambda: False)
    with (
        patch.object(studio_models, "get_whisper_manager") as speech,
        patch.object(studio_models, "get_translation_manager"),
    ):
        speech.return_value.backend_config.return_value = {"endpoint": "http://example.test"}
        speech.return_value.get_all_backends.return_value = [
            dict(name="subgen", configured=True, display_name="Subgen")
        ]
        options = studio_models.options()
        assert options["speech"] == []
        assert options["whisper_enabled"] is False
        speech.assert_not_called()


def test_selection_normalizes_regional_audio_instead_of_falling_back(monkeypatch):
    streams = [
        {"language": "jpn", "stream_index": 0, "codec": "aac", "channels": 2},
        {"language": "por-BR", "stream_index": 1, "codec": "aac", "channels": 2},
    ]
    monkeypatch.setattr(audio, "get_audio_streams", lambda _: streams)
    assert audio.select_audio_track("movie", "pt-BR") is streams[1]


@pytest.mark.parametrize("tag,pinned", [("ger", None), ("und", None), ("mul", None), ("eng", 1)])
def test_queue_declines_wrong_or_unidentified_audio(monkeypatch, tag, pinned):
    queue = WhisperQueue()
    job = WhisperJob(job_id="speech", file_path="film")
    queue._jobs["speech"] = job
    track = dict(stream_index=pinned or 0, language=tag)
    monkeypatch.setattr("whisper.queue.select_audio_track", Mock(return_value=track))
    monkeypatch.setattr("whisper.queue.get_audio_track_by_index", Mock(return_value=track))
    monkeypatch.setattr("whisper.queue.update_whisper_job", Mock())
    extract = Mock(side_effect=AssertionError("unexpected extraction"))
    monkeypatch.setattr("whisper.queue.extract_audio_to_wav", extract)
    manager = Mock()
    queue._run_job("speech", "film", "ja", "ja", pinned, manager, None)
    extract.assert_not_called()
    manager.transcribe.assert_not_called()
    assert job.status == "failed"
    assert "language" in job.error


def test_faster_whisper_word_times_are_opt_in_and_relative(tmp_path, monkeypatch):
    backend = FasterWhisperBackend()
    model = Mock()
    word = SimpleNamespace(start=0.456, end=1.859, word=" Hallo", probability=0.98)
    segment = SimpleNamespace(start=0.0, end=2.0, text="Hallo", words=[word])
    info = SimpleNamespace(duration=2.5, language="de", language_probability=0.95)
    model.transcribe.return_value = ([segment], info)
    monkeypatch.setattr(backend, "_get_or_load_model", lambda: model)
    result = backend.transcribe("speech.wav", "de")
    assert model.transcribe.call_args.kwargs["word_timestamps"] is False
    assert "00:00:00,000 --> 00:00:02,000" in result.srt_content
    video = tmp_path / "test.mkv"
    video.touch()
    monkeypatch.setattr(studio_preview, "extract_audio_window_to_wav", Mock())
    timed = studio_preview.transcribe_selection(
        video,
        audio_index=1,
        language="de",
        start_ms=9000,
        end_ms=11500,
        backend=backend,
        word_timestamps=True,
    )
    assert model.transcribe.call_args.kwargs["word_timestamps"] is True
    assert model.transcribe.call_args.kwargs["vad_parameters"]["speech_pad_ms"] == 100
    assert "00:00:00,456 --> 00:00:01,859" in timed.srt_content
    assert [(w.start_ms, w.end_ms, w.text, w.probability) for w in timed.words] == [
        (456, 1859, "Hallo", 0.98)
    ]


def test_non_word_model_keeps_original_call(tmp_path, monkeypatch):
    backend = Mock(supports_word_timestamps=False)
    backend.transcribe.return_value = TranscriptionResult()
    video = tmp_path / "test.mkv"
    video.touch()
    monkeypatch.setattr(studio_preview, "extract_audio_window_to_wav", Mock())
    studio_preview.transcribe_selection(
        video,
        audio_index=1,
        language="de",
        start_ms=0,
        end_ms=2500,
        backend=backend,
        word_timestamps=True,
    )
    assert backend.transcribe.call_args.kwargs == {"task": "transcribe"}


def test_real_local_movie_selects_the_right_audio_signal(tmp_path):
    """Distinguish the actual tracks by frequency, not just ffprobe metadata."""
    import array
    import shutil
    import subprocess
    import sys
    import wave

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Optional ffmpeg tools not installed")
    clip = tmp_path / "test.mkv"
    wav = tmp_path / "audio.wav"
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=blue:size=128x64:duration=4",
    ]
    for freq in ("440", "880", "220"):
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency={freq}:duration=4"])
    subprocess.run(
        cmd
        + [
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-map",
            "3:a",
            "-metadata:s:a:0",
            "language=jpn",
            "-metadata:s:a:1",
            "language=ger",
            "-c:a",
            "pcm_s16le",
            "-c:v",
            "ffv1",
            str(clip),
        ],
        check=True,
        timeout=15,
    )
    assert studio_preview.media_info(clip, include_audio=True) == (4000, ["ja", "de", ""])
    assert studio_preview.media_duration_ms(clip) == 4000
    idx = audio.select_audio_track(str(clip), "de-DE")["stream_index"]
    assert idx == 1
    audio.extract_audio_window_to_wav(str(clip), idx, str(wav), 0.5, 1, studio_video=True)
    with wave.open(str(wav)) as reader:
        assert reader.getframerate() == 16000
        assert abs(reader.getnframes() - 16000) <= 32
        samples = array.array("h", reader.readframes(16000))
        if sys.byteorder == "big":
            samples.byteswap()
        hz = sum(1 for x, y in zip(samples, samples[1:]) if x < 0 <= y)
        assert abs(hz - 880) <= 3


def test_english_only_model_never_forces_a_different_spoken_language(monkeypatch):
    backend = FasterWhisperBackend()
    model = Mock()
    model.model.is_multilingual = False
    monkeypatch.setattr(backend, "_get_or_load_model", lambda: model)
    result = backend.transcribe("speech.wav", "ja")
    model.transcribe.assert_not_called()
    assert not result.success and "English" in result.error


@pytest.mark.parametrize("probability", [None, float("nan"), -1])
def test_unusable_word_alignment_preserves_segment_timing(monkeypatch, probability):
    backend = FasterWhisperBackend()
    model = Mock()
    word = SimpleNamespace(start=0.456, end=1.859, word=" Hallo", probability=probability)
    segment = SimpleNamespace(start=0.0, end=2.0, text="Hallo", words=[word])
    info = SimpleNamespace(duration=2.5, language="de", language_probability=0.95)
    model.transcribe.return_value = ([segment], info)
    monkeypatch.setattr(backend, "_get_or_load_model", lambda: model)
    result = backend.transcribe("speech.wav", "de", word_timestamps=True)
    assert result.success and not result.words
    assert "00:00:00,000 --> 00:00:02,000" in result.srt_content
