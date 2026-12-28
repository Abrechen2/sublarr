"""Whisper must hear the intended dialogue on the video's media timeline."""

import array
import json
import shutil
import subprocess
import sys
import wave
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from services.dubtitle import detector
from whisper import audio


def _streams(monkeypatch, tmp_path, *streams):
    video = tmp_path / "episode.mkv"
    video.touch()
    response = SimpleNamespace(returncode=0, stdout=json.dumps({"streams": streams}).encode())
    monkeypatch.setattr(audio.subprocess, "run", Mock(return_value=response))
    return str(video)


@pytest.mark.parametrize(
    "extra",
    [
        {"disposition": {"comment": 1}},
        {"disposition": {"visual_impaired": 1}},
        {"disposition": {"descriptions": 1}},
        {"disposition": {"clean_effects": 1}},
        {"tags": {"title": "Director's Commentary"}},
        {"tags": {"title": "English_Audio_Description"}},
        {"tags": {"title": "Audio-Deskription"}},
        {"tags": {"title": "Englisch (Audiodeskription)"}},
        {"tags": {"title": "English – Audio Description"}},
        {"tags": {"handler_name": "English [AD]"}},
        {"tags": {"title": "Produzentenkommentar"}},
        {"tags": {"title": "オーディオコメンタリー"}},
    ],
)
def test_automatic_selection_ignores_auxiliary_audio_but_preserves_manual_choice(
    tmp_path, monkeypatch, extra
):
    secondary = {
        "tags": {"language": "eng", **extra.get("tags", {})},
        "disposition": {"default": 1, **extra.get("disposition", {})},
    }
    movie = _streams(monkeypatch, tmp_path, secondary, {"tags": {"language": "en-US"}})
    assert audio.select_audio_track(movie, "en")["stream_index"] == 1
    assert audio.get_audio_track_by_index(movie, 0)["stream_index"] == 0


def test_prefer_the_default_dialogue_of_the_requested_language(tmp_path, monkeypatch):
    movie = _streams(
        monkeypatch,
        tmp_path,
        {"tags": {"language": "eng"}, "disposition": {"default": 1}},
        {"tags": {"language": "ger"}},
        {"tags": {"language": "deu"}, "disposition": {"default": 1}},
    )
    assert audio.select_audio_track(movie, "de-DE")["stream_index"] == 2


@pytest.mark.parametrize("tag", ["jpn", "und", "mul", ""])
def test_no_automatic_fallback_to_a_wrong_or_unknown_track(tmp_path, monkeypatch, tag):
    movie = _streams(monkeypatch, tmp_path, {"tags": {"language": tag}})
    with pytest.raises(RuntimeError, match="language"):
        audio.select_audio_track(movie, "en")


@pytest.mark.parametrize(
    "track",
    [
        {"language": "jpn"},
        {"language": "und"},
        {"language": "eng", "disposition": {"comment": 1}},
    ],
)
def test_dubtitle_does_not_send_an_unusable_track_to_whisper(monkeypatch, track):
    monkeypatch.setattr("translator._helpers._is_whisper_enabled", lambda: True)
    audio_track = {"stream_index": 0, **track}
    monkeypatch.setattr(audio, "select_audio_track", Mock(return_value=audio_track))
    extract = Mock(side_effect=RuntimeError("should not extract"))
    monkeypatch.setattr(audio, "extract_audio_window_to_wav", extract)
    manager = Mock()
    monkeypatch.setattr("whisper.get_whisper_manager", manager)
    assert detector._build_dub_transcript_windows("movie", 1800000) == []
    extract.assert_not_called()
    manager.assert_not_called()


@pytest.fixture
def delayed_movie(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Optional ffmpeg tools not installed")
    movie = tmp_path / "delayed.mkv"
    # Video starts at 0. Audio starts 1.5 s later and has a 1 s packet gap
    # at 3.5 s. The tone distinguishes true padding from compacted audio.
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=64x64:duration=7",
            "-itsoffset",
            "1.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000:duration=5",
            "-af",
            "aselect='not(between(t,3.5,4.5))'",
            "-metadata:s:a:0",
            "language=jpn",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            str(movie),
        ],
        check=True,
        timeout=15,
    )
    return str(movie)


def _samples(path):
    with wave.open(str(path)) as reader:
        assert reader.getframerate() == 16000
        assert reader.getnchannels() == 1
        samples = array.array("h", reader.readframes(reader.getnframes()))
        if sys.byteorder == "big":
            samples.byteswap()
        return samples


def _peak(samples, second):
    start = round(second * 16000)
    return max(abs(value) for value in samples[start : start + 800])


def test_full_audio_preserves_leading_silence_and_packet_gaps(delayed_movie, tmp_path):
    wav = tmp_path / "episode.wav"
    track = audio.select_audio_track(delayed_movie, "ja")
    audio.extract_audio_to_wav(delayed_movie, track["stream_index"], str(wav))
    samples = _samples(wav)
    assert len(samples) / 16000 == pytest.approx(6.5, abs=0.03)
    assert _peak(samples, 1.4) == 0
    assert _peak(samples, 1.51) > 1000
    assert _peak(samples, 4) == 0
    assert _peak(samples, 5) > 1000


@pytest.mark.parametrize("studio", [False, True])
@pytest.mark.parametrize("start, onset", [(0.5, 1), (2, 0), (4, 0.5)])
def test_sampling_is_relative_to_the_requested_window(
    delayed_movie, tmp_path, studio, start, onset
):
    wav = tmp_path / "scene.wav"
    audio.extract_audio_window_to_wav(delayed_movie, 0, str(wav), start, 1.5, studio_video=studio)
    samples = _samples(wav)
    assert len(samples) / 16000 == pytest.approx(1.5, abs=0.03)
    if onset:
        assert _peak(samples, onset - 0.15) == 0
    assert _peak(samples, onset + 0.1) > 1000


def test_silent_window_before_first_packet_stays_silent(delayed_movie, tmp_path):
    wav = tmp_path / "quiet.wav"
    audio.extract_audio_window_to_wav(delayed_movie, 0, str(wav), 0, 1)
    samples = _samples(wav)
    assert len(samples) == 16000
    assert not any(samples)
