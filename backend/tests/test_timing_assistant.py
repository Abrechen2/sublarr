import random
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from services import studio_sync


def _rows():
    rng = random.Random(222)
    t = 16000
    rows = []
    for _ in range(160):
        t += rng.randrange(2700, 6100)
        rows.append([t, t + 1180])
    return rows


@pytest.mark.parametrize("kind", ["aligned", "offset", "drift", "cut"])
def test_timing_preview_finds_and_corrects_the_whole_timeline(kind, tmp_path):
    media = tmp_path / "ep.mkv"
    media.touch()
    rows = _rows()

    def change(t, i):
        if kind == "drift":
            return round(t * 25025 / 24000)
        if kind == "offset":
            return t + 3200
        if kind == "cut" and i >= 40:
            return t + 6000
        return t

    candidate = [[change(s, i), change(e, i)] for i, (s, e) in enumerate(rows)]
    ref = SimpleNamespace(starts=[s / 1000 for s, _ in rows], language="en")
    with (
        patch("services.agreement_tracks.embedded_tracks", return_value=([ref], False)),
        patch("services.studio_sync._audio", side_effect=AssertionError),
    ):
        report = studio_sync.analyze(media, 0, candidate, 45000)
    assert report["kind"] == kind
    assert report["source"] == "embedded"
    assert report["samples"][0]["index"] < report["samples"][-1]["index"]
    for i, (start, end) in enumerate(report["rows"]):
        assert abs(start - rows[i][0]) < 250 and abs(end - rows[i][1]) < 250


def test_conflicting_embedded_timings_never_choose_the_first(tmp_path):
    media = tmp_path / "ep.mkv"
    media.touch()
    rows = _rows()
    refs = [SimpleNamespace(starts=[s / 1000 + d for s, _ in rows], language="de") for d in (1, 5)]
    with patch("services.agreement_tracks.embedded_tracks", return_value=(refs, False)):
        result = studio_sync.analyze(media, 1, rows, 45000)
    assert result["kind"] == "conflict" and not result["rows"]


def test_audio_fallback_keeps_the_requested_track_and_does_not_promote_weak_evidence(tmp_path):
    media = tmp_path / "ep.mkv"
    media.touch()
    rows = _rows()
    with (
        patch("services.agreement_tracks.embedded_tracks", return_value=([], False)),
        patch("services.studio_sync._audio", return_value=(1230, [])) as audio,
    ):
        result = studio_sync.analyze(media, 2, rows, 45000)
    assert audio.call_args.args[1] == 2
    assert result["kind"] == "uncertain" and not result["rows"]


def test_local_word_check_does_not_expose_text_or_contact_a_remote(tmp_path):
    words = [SimpleNamespace(start_ms=1250, end_ms=1610, probability=0.97, text="private")]
    with (
        patch(
            "services.studio_models.options",
            return_value={
                "speech": [
                    dict(id="remote", local=False),
                    dict(id="local:base", word_timestamps=True, local=True, blocked=False),
                ]
            },
        ),
        patch("services.studio_models.speech_backend") as load,
        patch(
            "services.studio_preview.transcribe_selection",
            return_value=SimpleNamespace(success=True, words=words),
        ) as infer,
    ):
        with pytest.raises(ValueError):
            studio_sync.sample(tmp_path, 0, [10000, 11000], "remote", "de")
        load.assert_not_called()
        result = studio_sync.sample(tmp_path, 0, [10000, 11000], "local:base", "de")
        assert infer.call_args.kwargs["word_timestamps"]
        assert result == {"speech_ms": infer.call_args.kwargs["start_ms"] + 1250}
        assert "private" not in str(result)


def test_timing_post_is_scoped_and_limited(client, tmp_path, monkeypatch):
    from routes import video

    folder = tmp_path / "media"
    folder.mkdir()
    path = folder / "test.mkv"
    path.touch()
    monkeypatch.setattr(video, "map_path", lambda x: x)
    settings = SimpleNamespace(studio_enabled=True, media_path=str(folder))
    monkeypatch.setattr(video, "get_settings", lambda: settings)

    def post(**params):
        return client.post(
            "/api/v1/studio/timing",
            json={"path": str(path), "start_ms": 0, "audio": 1, "rows": _rows(), **params},
        )

    settings.studio_enabled = False
    assert post().status_code == 403
    settings.studio_enabled = True
    assert post(path=str(tmp_path / "outside.mkv")).status_code == 403
    assert post(rows=[[1, True]] * 10).status_code == 400
    analyze = Mock(return_value={"kind": "uncertain", "rows": []})
    monkeypatch.setattr(studio_sync, "analyze", analyze)
    reply = post()
    assert reply.status_code == 200 and "no-store" in reply.headers["Cache-Control"]
    assert analyze.call_args.args[:2] == (path, 1)


def test_close_clock_conversions_choose_the_most_precise_fit():
    # 25/24 and 25/23.976 both fit within 300 ms on a short episode.
    from subtitle_timing import diagnose

    original = [row[0] / 1000 for row in _rows()[:80]]
    candidate = [round(t * 25025 / 24000, 3) for t in original]
    result = diagnose(original, candidate)
    assert result.kind == "drift"
    _, scale, correction = result.segments[0]
    assert max(abs(c * scale + correction - r) for c, r in zip(candidate, original)) < 0.003


def test_pending_reference_or_disagreement_falls_back_to_audio_instead_of_one_track(tmp_path):
    media = tmp_path / "ep.mkv"
    rows = _rows()
    times = [s / 1000 for s, _ in rows]
    ref = SimpleNamespace(starts=[t + 1 for t in times])
    with (
        patch("services.agreement_tracks.embedded_tracks", return_value=([ref], True)),
        patch("services.studio_sync._audio", return_value=(0, times)),
    ):
        result = studio_sync.analyze(media, 0, rows, 45000)
        assert result["source"] == "audio" and result["kind"] == "aligned"
    with patch("services.studio_sync._audio", return_value=(4000, times)):
        result = studio_sync.analyze(media, 0, rows, 45000, mode="audio")
        assert result["kind"] == "conflict" and not result["rows"]


@pytest.mark.parametrize(
    "forced, title, codecs, expected",
    [
        (False, "Full", ["mov_text"], "embedded"),
        (True, "Full", ["mov_text"], "audio"),
        (False, "Signs & Songs", ["mov_text"], "audio"),
        (False, "Full", ["mov_text", "mov_text"], "audio"),
    ],
)
def test_studio_reads_one_unambiguous_mp4_text_track_without_raw_copy(
    tmp_path, forced, title, codecs, expected
):
    from pathlib import Path

    import pysubs2

    media = tmp_path / "movie.mp4"
    media.touch()
    rows = _rows()
    streams = [
        dict(sub_index=i + 2, codec=c, lang="eng", title=title, forced=forced)
        for i, c in enumerate(codecs)
    ]

    def extract(path, stream, out):
        assert stream["sub_index"] == 2
        doc = pysubs2.SSAFile()
        for start, end in rows:
            doc.append(pysubs2.SSAEvent(start=start, end=end, text="This is spoken dialogue."))
        doc.save(str(out))

    with (
        patch("services.subtitle_health.raw_io.list_subtitle_streams", return_value=streams),
        patch("services.subtitle_health.raw_io.extract_track_raw", side_effect=AssertionError),
        patch("ass_probe.extract_subtitle_stream", side_effect=extract) as read,
        patch("services.studio_sync._audio", return_value=(None, [])),
    ):
        answer = studio_sync.analyze(media, 0, rows, 45000)
        assert answer["source"] == expected
        if expected == "embedded":
            assert answer["kind"] == "aligned"
            assert not Path(read.call_args.args[-1]).exists()
        else:
            read.assert_not_called()


def test_mp4_track_label_and_timeout_fall_back_to_audio(tmp_path):
    import subprocess

    from services import agreement_tracks

    media = tmp_path / "movie.mp4"
    media.touch()
    stream = {
        "codec_type": "subtitle",
        "codec_name": "mov_text",
        "tags": {"handler_name": "Signs & Songs"},
    }
    with (
        patch("ass_probe.get_media_streams", return_value={"streams": [stream]}),
        patch(
            "ass_probe.extract_subtitle_stream",
            side_effect=subprocess.TimeoutExpired("ffmpeg", 300),
        ) as extract,
        patch("services.studio_sync._audio", return_value=(None, [])),
    ):
        assert studio_sync.analyze(media, 0, _rows(), 45000)["source"] == "audio"
        extract.assert_not_called()
        stream["tags"]["handler_name"] = "Full dialogue"
        agreement_tracks.clear_cache()
        assert studio_sync.analyze(media, 0, _rows(), 45000)["source"] == "audio"
        extract.assert_called_once()


def _two_scenes():
    rows = _rows()
    # Long pauses on both sides of the last line of the first scene.
    for i in range(79, len(rows)):
        gap = 15000 if i == 79 else 75000
        rows[i] = [t + gap for t in rows[i]]
    shifted = [[t + (5100 if i >= 80 else 0) for t in pair] for i, pair in enumerate(rows)]
    return rows, shifted


@pytest.mark.parametrize("source", ["embedded", "audio"])
def test_cut_missing_boundary_cue_never_uses_the_earliest_tied_split(tmp_path, source):
    rows, shifted = _two_scenes()
    reference = [s / 1000 for i, (s, _) in enumerate(rows) if i != 79]
    tracks = [SimpleNamespace(starts=reference)] if source == "embedded" else []
    with (
        patch("services.agreement_tracks.embedded_tracks", return_value=(tracks, False)),
        patch("services.studio_sync._audio", return_value=(0, reference)) as audio,
    ):
        result = studio_sync.analyze(
            tmp_path, 0, shifted, 45000, mode="auto" if tracks else "audio"
        )
    assert result["source"] == source
    assert result["kind"] == "ambiguous_cut"
    assert result["rows"] == [] and "hint_ms" not in result
    assert [s["index"] for s in result["samples"]] == [78, 79, 80]
    assert audio.call_count == (0 if tracks else 1)


def test_cut_requires_a_clear_side_for_non_dialogue_rows(tmp_path):
    rows, shifted = _two_scenes()
    dialogue = list(range(len(shifted)))
    reference = [SimpleNamespace(starts=[s / 1000 for s, _ in rows])]
    with patch("services.agreement_tracks.embedded_tracks", return_value=(reference, False)):
        assert studio_sync.analyze(tmp_path, 0, shifted, 45000)["rows"] == rows
        start = shifted[80][0]
        for sign in ([start - 20000, start - 15000], [start - 2500, start + 300]):
            answer = studio_sync.analyze(tmp_path, 0, [*shifted, sign], 45000, dialogue=dialogue)
            assert answer["kind"] == "ambiguous_cut" and not answer["rows"]
            assert {"index": len(shifted)} in answer["samples"]


def test_unresolved_cut_keeps_veto_on_whole_file_shift():
    import subtitle_timing

    rows, shifted = _two_scenes()
    ref = [s / 1000 for i, (s, _) in enumerate(rows) if i != 79]
    candidate = [s / 1000 for s, _ in shifted]
    finding = subtitle_timing.diagnose(ref, candidate)
    assert finding.kind == "cut" and not finding.segments
    assert subtitle_timing.align(ref, candidate).review_kind == "cut"
