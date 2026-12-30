"""Word alignment and display durations for speech drafts only."""

from types import SimpleNamespace
from unittest.mock import Mock

import pysubs2
import pytest

from whisper.faster_whisper_backend import FasterWhisperBackend


def transcribe(*groups, duration=120.0, draft=True):
    engine = FasterWhisperBackend()
    model = Mock()
    segments = []
    for group in groups:
        words = [SimpleNamespace(start=a, end=b, word=t, probability=0.94) for a, b, t in group]
        segments.append(
            SimpleNamespace(
                start=group[0][0],
                end=group[-1][1],
                words=words,
                text="".join(w.word for w in words),
            )
        )
    info = SimpleNamespace(duration=duration, language="ja", language_probability=0.96)
    model.transcribe.return_value = (iter(segments), info)
    engine._get_or_load_model = lambda: model
    result = engine.transcribe("speech.wav", "ja", word_timestamps=True, subtitle_draft=draft)
    assert result.success, result.error
    cues = pysubs2.SSAFile.from_string(result.srt_content, format_="srt")
    assert result.segment_count == len(cues)
    assert all(0 <= c.start < c.end <= duration * 1000 for c in cues)
    assert all(a.end <= b.start for a, b in zip(cues, cues[1:]))
    return cues, result.words


def test_vad_pause_with_zero_length_token_does_not_span_silence():
    cues, words = transcribe([(1, 1.6, "はい"), (22, 22, "あ"), (22, 22.4, "の"), (80, 81, "花。")])
    assert [c.plaintext for c in cues] == ["はい", "あの", "花。"]
    assert [c.start for c in cues] == [1000, 22000, 80000]
    assert all(650 <= c.duration <= 2000 for c in cues)
    assert not words  # incomplete alignment is never evidence for Studio sync


def test_pause_preserves_punctuation_and_word_onsets():
    cues, words = transcribe(
        [(0, 0.2, " Es"), (0.2, 0.55, " geht."), (4, 4.2, " Ja!")], duration=4.4
    )
    assert [c.plaintext for c in cues] == ["Es geht.", "Ja!"]
    assert cues[0].end < 2000 and cues[-1].end == 4400
    assert [w.start_ms for w in words] == [0, 200, 4000]


def test_continuous_speech_splits_at_words_without_losing_text():
    group = [(i * 0.5, (i + 1) * 0.5, " 東京") for i in range(32)]
    cues, words = transcribe(group)
    assert 3 <= len(cues) <= 5
    assert all(c.duration <= 8000 for c in cues)
    assert " ".join(c.plaintext for c in cues) == " ".join(["東京"] * 32)
    assert len(words) == 32


def test_reading_time_uses_only_free_space_and_keeps_real_words():
    cues, words = transcribe(
        [(0, 0.6, " Das ist eine kurze Pause.")], [(1.5, 1.8, " Ja.")], duration=3
    )
    assert [c.start for c in cues] == [0, 1500]
    assert 1250 <= cues[0].end <= 1500
    assert cues[1].duration >= 650
    assert [w.end_ms for w in words] == [600, 1800]


def test_zero_length_prefix_cannot_pull_the_next_scene_into_a_pause():
    cues, _ = transcribe([(1, 1, "そ"), (19, 19.5, "の"), (19.5, 20, "空。")])
    assert [c.plaintext for c in cues] == ["その空。"]
    assert cues[0].start == 19000


def test_contiguous_short_fragment_stays_readable_without_changing_words():
    cues, words = transcribe([(1, 1.18, "明日")], [(1.18, 2.5, "行こう。")], duration=4)
    assert [c.plaintext for c in cues] == ["明日行こう。"]
    assert [w.start_ms for w in words] == [1000, 1180]


def test_short_latin_fragment_preserves_word_boundary():
    cues, _ = transcribe([(0, 0.3, " Es")], [(0.3, 1.8, " geht weiter.")], duration=2)
    assert [c.plaintext for c in cues] == ["Es geht weiter."]


def test_free_time_before_a_fast_line_is_bounded():
    cues, _ = transcribe([(1, 1.8, " Ein kleines bisschen zu schnell.")], [(1.8, 3, " Gut.")])
    assert 800 <= cues[0].start < 1000 and cues[0].end == 1800
    assert cues[1].start == 1800


def test_automatic_drafts_preserve_quiet_edges_but_studio_keeps_precise_padding(monkeypatch):
    from whisper import WhisperManager

    manager = WhisperManager()
    backend = FasterWhisperBackend()
    model = Mock()
    model.transcribe.return_value = (
        [],
        SimpleNamespace(duration=4, language="de", language_probability=1.0),
    )
    monkeypatch.setattr(backend, "_get_or_load_model", lambda: model)
    monkeypatch.setattr(manager, "get_active_backend", lambda: backend)
    monkeypatch.setattr(manager, "_get_circuit_breaker", Mock())
    assert manager.transcribe("speech.wav", "de", precise=True).success
    assert model.transcribe.call_args.kwargs["vad_parameters"]["speech_pad_ms"] == 250
    assert backend.transcribe("speech.wav", "de", word_timestamps=True).success
    assert model.transcribe.call_args.kwargs["vad_parameters"]["speech_pad_ms"] == 100


def test_studio_match_uses_spoken_interval_not_padded_display():
    cues, _ = transcribe([(1, 1.2, "はい")], draft=False)
    assert (cues[0].start, cues[0].end) == (1000, 1200)


def test_studio_full_draft_requests_local_display_timing(tmp_path, monkeypatch):
    from services import studio_preview

    backend = Mock(supports_word_timestamps=True)
    backend.name = "faster_whisper"
    video = tmp_path / "test.mkv"
    video.touch()
    monkeypatch.setattr(studio_preview, "extract_audio_window_to_wav", Mock())
    studio_preview.transcribe_selection(
        video, audio_index=0, language="ja", start_ms=0, end_ms=60000, backend=backend
    )
    assert backend.transcribe.call_args.kwargs == {
        "task": "transcribe",
        "word_timestamps": True,
        "subtitle_draft": True,
    }


def test_trailing_instant_punctuation_does_not_restore_silence():
    cues, _ = transcribe([(0, 0.3, "はい"), (6.4, 6.4, "！")])
    assert [c.plaintext for c in cues] == ["はい！"]
    assert cues[0].end == 800


@pytest.mark.parametrize(("a", "b"), [("don", "'t"), ("RC", "7"), ("Ruhe", "!"), ("한", " 글")])
def test_join_keeps_exact_token_boundaries(a, b):
    cues, _ = transcribe([(0, 0.2, a)], [(0.2, 0.9, b)])
    assert [c.plaintext for c in cues] == [a + b]


def test_sustained_decoder_loop_only_stops_automatic_delivery():
    from whisper.base import TranscriptionResult
    from whisper.queue import validate_transcript

    def transcript(count):
        result = TranscriptionResult(
            srt_content="\n".join(
                f"{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},900\nWir hören weiter{'!' if i % 2 else '.'}\n"
                for i in range(1, count + 1)
            )
        )
        return result

    validate_transcript(transcript(5), "de", automatic=True)
    validate_transcript(transcript(25), "de")
    with pytest.raises(ValueError, match="repeated"):
        validate_transcript(transcript(25), "de", automatic=True)


def speech_result(durations_ms, *, gap_ms=500):
    from whisper.base import TranscriptionResult

    subs, start = pysubs2.SSAFile(), 0
    for i, duration in enumerate(durations_ms):
        subs.append(pysubs2.SSAEvent(start=start, end=start + duration, text=f"Zeile {i}."))
        start += duration + gap_ms
    return TranscriptionResult(
        srt_content=subs.to_string("srt"),
        segment_count=len(durations_ms),
        duration_seconds=start / 1000,
    )


def test_one_over_long_cue_is_shortened_and_the_transcript_kept():
    from whisper.queue import validate_transcript

    result = speech_result([2000] * 150 + [12000] + [2000] * 160)

    validate_transcript(result, "de", automatic=True)

    cues = pysubs2.SSAFile.from_string(result.srt_content, format_="srt")
    assert [c.plaintext for c in cues] == [f"Zeile {i}." for i in range(311)]
    assert cues[150].duration == 10000
    assert cues[151].start == 150 * 2500 + 12500  # no other timing moves
    assert len(result.reading_limits) == 311
    assert result.segment_count == 311


@pytest.mark.parametrize(
    "durations",
    [
        [2000] * 100 + [45000],  # longer than a whole decoder window
        [2000] * 90 + [12000] * 10,  # long cues are the rule, not an outlier
    ],
)
def test_really_unreliable_timing_is_still_rejected(durations):
    from whisper.queue import validate_transcript

    result = speech_result(durations)
    original = result.srt_content

    with pytest.raises(ValueError, match="Unreliable speech timing"):
        validate_transcript(result, "de", automatic=True)
    assert result.srt_content == original


@pytest.mark.parametrize("problem", ["overlap", "past_audio_end"])
def test_shortening_never_hides_another_timing_fault(problem):
    from whisper.queue import validate_transcript

    if problem == "overlap":
        result = speech_result([12000, 2000], gap_ms=-1000)
        result.duration_seconds = 60
    else:
        result = speech_result([2000, 12000])
        result.duration_seconds = 13

    with pytest.raises(ValueError, match="Unreliable speech timing"):
        validate_transcript(result, "de", automatic=True)
