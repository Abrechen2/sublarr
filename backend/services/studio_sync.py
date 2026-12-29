"""Non-destructive Studio timing proposals. Only times cross the API boundary."""

from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

import pysubs2

from services import agreement_tracks, sync_evidence
from subtitle_timing import MIN_CUES, diagnose


def _valid(pair):
    return (
        isinstance(pair, list)
        and len(pair) == 2
        and all(type(v) is int for v in pair)
        and 0 <= pair[0] < pair[1] <= 86_400_000
    )


def _validate(rows):
    if not isinstance(rows, list) or not 5 <= len(rows) <= 10000 or not all(map(_valid, rows)):
        raise ValueError("Invalid cue timings")


def _audio(media: Path, audio: int, rows):
    from security_utils import safe_subprocess_arg
    from services.sync_engines.concurrency import nice_prefix
    from services.sync_preview import _locked_subprocess, _parse_ffsubsync_shift

    subs = pysubs2.SSAFile()
    for start, end in rows:
        subs.append(pysubs2.SSAEvent(start=start, end=end, text="Speech"))
    subs.sort()
    with TemporaryDirectory(prefix="studio-timing-") as work:
        source = Path(work, "source.srt")
        subs.save(str(source))
        result, speech = sync_evidence.measure(
            [
                *nice_prefix(),
                "ffsubsync",
                safe_subprocess_arg(str(media)),
                "--reference-stream",
                f"0:a:{audio}",
                "--no-fix-framerate",
                "-i",
                str(source),
                "-o",
                str(Path(work, "result.srt")),
            ],
            lambda args: _locked_subprocess(args, 120),
        )
        if result.returncode:
            raise RuntimeError("Alignment failed")
        shift = _parse_ffsubsync_shift(result.stderr + result.stdout)
        return shift, sync_evidence.speech_starts(speech)


def estimate(media: Path, audio: int, rows, limit_ms: int):
    """Legacy clients only understand a single, bounded offset."""
    _validate(rows)
    shift, starts = _audio(media, audio, rows)
    if shift is None or abs(shift) > limit_ms:
        raise RuntimeError("Unreliable offset")
    if len(starts) >= MIN_CUES:
        finding = diagnose(starts, sorted({s / 1000 for s, _ in rows}))
        if (
            finding.kind not in ("offset", "aligned")
            or abs(finding.segments[0][2] * 1000 - shift) > 750
        ):
            raise RuntimeError("Not a constant offset")
    return shift


def _map(pair, segments):
    start, end = pair
    _, scale, shift = next(seg for seg in reversed(segments) if seg[0] <= start / 1000)
    return [round(t * scale + shift * 1000) for t in (start, end)]


def _cut_review(source, indices):
    # Keep the number of local speech checks bounded even with dense ASS effects.
    return {
        "source": source,
        "kind": "ambiguous_cut",
        "rows": [],
        "samples": [{"index": i} for i in indices[:8]],
    }


def _suggest(rows, dialogue, verdict, source, limit_ms):
    """Check all rows including signs, not just the spoken lines used for the fit."""
    if verdict.review_starts:
        starts = {round(s * 1000) for s in verdict.review_starts}
        indices = [i for i in dialogue if rows[i][0] in starts]
        return _cut_review(source, sorted(indices, key=lambda i: rows[i][0]))
    segments = verdict.segments
    if not segments:
        return {"source": source, "kind": "uncertain", "rows": []}
    if any(abs(shift) * 1000 > limit_ms for _, _, shift in segments):
        return {"source": source, "kind": "limit", "rows": []}
    corrected = [_map(pair, segments) for pair in rows]
    if not all(map(_valid, corrected)):
        return {"source": source, "kind": "bounds", "rows": []}
    ordered = sorted(dialogue, key=lambda i: rows[i][0])
    checks = {ordered[0], ordered[len(ordered) // 2], ordered[-1]}
    for start, _, _ in segments[1:]:
        before = [i for i in ordered if rows[i][0] / 1000 < start]
        after = [i for i in ordered if rows[i][0] / 1000 >= start]
        if not before or not after:
            return {"source": source, "kind": "bounds", "rows": []}
        last = rows[before[-1]][0]
        first = rows[after[0]][0]
        # An intervening sign has no dialogue anchor. A cue spanning the cut
        # cannot safely be mapped using only the section in which it starts.
        unclear = [i for i, (a, b) in enumerate(rows) if last < a < first or a < first < b]
        if unclear:
            return _cut_review(source, unclear)
        if any(
            a < first and corrected[i][1] > corrected[after[0]][0] for i, (a, _) in enumerate(rows)
        ):
            return {"source": source, "kind": "bounds", "rows": []}
        checks.update([before[-1], after[0]])
    return {
        "kind": verdict.kind,
        "source": source,
        "match": round(verdict.match * 100),
        "rows": corrected,
        "samples": [{"index": i} for i in sorted(checks, key=lambda i: rows[i][0])],
        "cuts": [round(s * 1000) for s, _, _ in segments[1:]],
    }


def analyze(media: Path, audio: int, rows, limit_ms: int, *, mode="auto", dialogue=None):
    """Use cached dialogue first, with at most one new extraction. Explicit audio bypasses it."""
    _validate(rows)
    if mode not in ("auto", "audio"):
        raise ValueError("Invalid reference")
    if dialogue is None:
        dialogue = list(range(len(rows)))
    if (
        not isinstance(dialogue, list)
        or not 5 <= len(dialogue) <= len(rows)
        or not all(type(i) is int and 0 <= i < len(rows) for i in dialogue)
        or len(set(dialogue)) != len(dialogue)
    ):
        raise ValueError("Invalid dialogue")
    times = sorted({rows[i][0] / 1000 for i in dialogue})
    if mode == "auto" and len(times) >= MIN_CUES:
        try:
            tracks, pending = agreement_tracks.embedded_tracks(str(media), [1])
            # A partial cache can hide a conflicting track. Never infer consensus
            # from an arbitrary prefix, even on videos with many languages.
            if pending or len(tracks) > 8:
                tracks = []
            elif not tracks:
                fallback = agreement_tracks.mp4_timing_track(str(media))
                if fallback is not None:
                    tracks = [fallback]
        except (OSError, RuntimeError, ValueError, TimeoutExpired):
            tracks = []
        proposals = []
        for track in tracks:
            fit = diagnose(track.starts, times)
            if fit.review_starts:
                return _suggest(rows, dialogue, fit, "embedded", limit_ms)
            if fit.segments:
                proposals.append(fit)
        if proposals:
            best = max(proposals, key=lambda x: x.match)
            for other in proposals:
                if other.kind != best.kind or any(
                    abs(_map(r, best.segments)[0] - _map(r, other.segments)[0]) > 350 for r in rows
                ):
                    return {"source": "embedded", "kind": "conflict", "rows": []}
            return _suggest(rows, dialogue, best, "embedded", limit_ms)
    shift, starts = _audio(media, audio, [rows[i] for i in dialogue])
    verdict = diagnose(starts, times)
    if (
        verdict.segments
        and verdict.kind in ("aligned", "offset")
        and (shift is None or abs(verdict.segments[0][2] * 1000 - shift) > 750)
    ):
        return {"source": "audio", "kind": "conflict", "rows": []}
    if verdict.segments or verdict.review_starts:
        return _suggest(rows, dialogue, verdict, "audio", limit_ms)
    # A global peak alone is useful as a manual hint but never a verified correction.
    if shift is not None and abs(shift) > limit_ms:
        return {"source": "audio", "kind": "limit", "rows": []}
    return {"source": "audio", "kind": "uncertain", "rows": [], "hint_ms": shift}


def sample(media: Path, audio: int, pair, model: str, language: str):
    """Look for a local word onset near a checkpoint. Do not return or replace dialogue."""
    import re

    from services import studio_models, studio_preview

    if (
        not _valid(pair)
        or not isinstance(language, str)
        or not re.fullmatch("[a-z]{2,3}", language)
        or language == "und"
    ):
        raise ValueError("Invalid sample")
    choice = next((x for x in studio_models.options()["speech"] if x["id"] == model), None)
    if (
        not choice
        or not choice.get("local")
        or choice.get("blocked")
        or not choice.get("word_timestamps")
    ):
        raise ValueError("Select an available local speech model")
    start = max(0, pair[0] - 2000)
    result = studio_preview.transcribe_selection(
        media,
        audio_index=audio,
        language=language,
        start_ms=start,
        end_ms=min(86400000, pair[1] + 1500, pair[0] + 6000),
        backend=studio_models.speech_backend(model, True),
        word_timestamps=True,
    )
    if not result.success:
        raise RuntimeError("Speech analysis failed")
    # Only starts following silence are evidence. The first word in a trimmed
    # recording may be mid-sentence, so ignore a clipped leading boundary.
    onsets = []
    last_end = None
    for word in result.words:
        if (
            (last_end is None and (start == 0 or word.start_ms > 150))
            or last_end is not None
            and word.start_ms - last_end >= 300
        ):
            if word.probability >= 0.55 and abs(start + word.start_ms - pair[0]) <= 1500:
                onsets.append(start + word.start_ms)
        last_end = word.end_ms
    return {"speech_ms": onsets[0] if len(onsets) == 1 else None}
