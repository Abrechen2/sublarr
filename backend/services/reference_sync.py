"""Rescue a rejected constant offset only when independent dialogue tracks agree."""

import bisect
import re
from collections import Counter
from pathlib import Path
from statistics import median
from time import monotonic

from services import agreement_tracks
from subtitle_dialogue import dialogue_starts

MAX_SHIFT = 180_000
MAX_LINES = 3000
SRT = re.compile(rb"(?m)^(\d{2}:\d{2}:\d{2},\d{3})([ \t]+-->[ \t]+)(\d{2}:\d{2}:\d{2},\d{3})")
ASS = re.compile(
    rb"(?m)^((?:Dialogue|Comment):[^,]*,)(\d+:\d{2}:\d{2}\.\d{2}),(\d+:\d{2}:\d{2}\.\d{2}),"
)


class ReviewRequiredError(ValueError):
    """Dialogue matches but changing the file needs a human decision."""


class ReferencePendingError(RuntimeError):
    """Not every embedded track was read in this pass: no verdict yet, retry later.

    The extraction budget per pass is small; the tracks it did read are cached,
    so a later attempt gets further. Not a human decision, so never terminal.
    """


def _match(a, b, offset):
    """One vote per reference line, across the entire episode."""
    matched = []
    last = -1
    for i, t in enumerate(a):
        j = bisect.bisect_left(b, t + offset)
        k = min(
            (k for k in (j - 1, j) if last < k < len(b)),
            key=lambda k: abs(b[k] - t - offset),
            default=None,
        )
        if k is not None and abs(b[k] - t - offset) <= 400:
            matched.append((i, b[k] - t))
            last = k
    return matched


def estimate(starts, reference):
    """Find a unique peak, then refine it with the median of matched starts."""
    a, b = ([round(1000 * t) for t in values if t > 0] for values in (starts, reference))
    if not (60 <= len(a) <= MAX_LINES and 60 <= len(b) <= MAX_LINES and a[-1] - a[0] >= 180000):
        return None
    votes: Counter[int] = Counter()
    for t in a:
        lo = bisect.bisect_left(b, t - MAX_SHIFT)
        hi = bisect.bisect_right(b, t + MAX_SHIFT)
        votes.update(round((u - t) / 200) * 200 for u in b[lo:hi])
    peaks: list[tuple[int, int]] = []
    for offset, _ in votes.most_common(30):
        if any(abs(offset - d) < 900 for _, d in peaks):
            continue
        hits = _match(a, b, offset)
        if hits:
            refined = round(median([delta for _, delta in hits]))
            peaks.append((len(_match(a, b, refined)), refined))
    peaks.sort(reverse=True)
    if not peaks:
        return None
    count, shift = peaks[0]
    if count < 0.82 * len(a) or count < 0.44 * len(b) or abs(shift) > MAX_SHIFT:
        return None
    if len(peaks) > 1 and count - peaks[1][0] < 0.20 * len(a):
        return None
    matches = _match(a, b, shift)
    for i in range(4):
        local = [d for idx, d in matches if i * len(a) // 4 <= idx < (i + 1) * len(a) // 4]
        if len(local) < 0.17 * len(a) or abs(median(local) - shift) > 180:
            return None
    return shift


def consensus(starts, tracks):
    shifts = []
    languages = set()
    for track in tracks:
        language = getattr(track, "language", None)
        if not language or language == "und":
            continue
        shift = estimate(starts, track.starts)
        if shift is not None:
            shifts.append(shift)
            languages.add(language)
    if len(languages) < 2 or max(shifts) - min(shifts) > 180:
        return None
    return round(median(shifts) / 10) * 10


def _ms(raw):
    h, m, s, part = map(int, re.split(rb"[:,.]", raw))
    return ((h * 60 + m) * 60 + s) * 1000 + part * (10 if b"." in raw else 1)


def retime(data, fmt, shift, duration, *, prefix=()):
    """Preserve raw text, style sections, comments and line endings byte for byte.

    A prefix is an explicit sequence of reviewed time ranges in video time.
    Never infer lost boundaries by zipping two languages line by line.
    """
    ass = fmt == "ass"
    if fmt not in ("ass", "srt") or not duration or not 0 < duration < 86400:
        raise ReviewRequiredError("Unsupported format or missing duration")
    pattern = ASS if ass else SRT
    count = 0

    def stamp(t):
        h, rest = divmod(t, 3600000)
        m, rest = divmod(rest, 60000)
        s, part = divmod(rest, 1000)
        if ass:
            return f"{h}:{m:02}:{s:02}.{part // 10:02}".encode()
        return f"{h:02}:{m:02}:{s:02},{part:03}".encode()

    def change(match):
        nonlocal count
        begin, end = _ms(match[2 if ass else 1]), _ms(match[3])
        if count < len(prefix):
            if begin != 0 or end > 400 or ass:
                raise ReviewRequiredError("Prefix is not a clipped SRT")
            start, stop = prefix[count]
        else:
            if begin == 0 and shift > 0 and end <= 400:
                raise ReviewRequiredError("Clipped opening needs reviewed timings")
            start, stop = begin + shift, end + shift
        if (
            start < 0
            or stop <= start
            or stop > duration * 1000 + 500
            or (count == len(prefix) and prefix and start < prefix[-1][1])
        ):
            raise ReviewRequiredError("Invalid or truncated timing")
        count += 1
        if ass:
            return match[1] + stamp(start) + b"," + stamp(stop) + b","
        return stamp(start) + match[2] + stamp(stop)

    if any(
        not (0 <= start < end) or (i > 0 and prefix[i - 1][1] > start)
        for i, (start, end) in enumerate(prefix)
    ):
        raise ReviewRequiredError("Invalid prefix")
    result = pattern.sub(change, data)
    expected = len(re.findall(rb"(?im)^(?:Dialogue|Comment):", data)) if ass else data.count(b"-->")
    if not count or count != expected or count <= len(prefix):
        raise ReviewRequiredError("Incomplete timestamp rewrite")
    return result


def plan(data, fmt, tracks, duration, *, prefix=()):
    starts = dialogue_starts(data)
    if not starts:
        return None
    _check_timelines(starts, tracks)
    return _offset_plan(data, fmt, tracks, duration, starts, prefix=prefix)


def _check_timelines(starts, tracks):
    from subtitle_timing import diagnose

    kinds = set()
    offsets = []
    # A clock change or cut explains the mismatch, but cannot be fixed by
    # one constant offset. Do not send that download to the quarantine.
    for track in tracks:
        evidence = diagnose(track.starts, starts, limit=MAX_SHIFT / 1000)
        if evidence.kind in ("drift", "cut"):
            raise ReviewRequiredError(f"Possible {evidence.kind} against embedded dialogue")
        kinds.add(evidence.kind)
        if evidence.kind in ("aligned", "offset"):
            offsets.append(round(evidence.segments[0][2] * 1000))
    # A shorter track can clearly contradict the other languages even if
    # estimate() cannot use it to authorize the correction.
    if offsets and max(offsets) - min(offsets) > 180:
        raise ReviewRequiredError("Found conflicting dialogue references")
    return kinds


def _offset_plan(data, fmt, tracks, duration, starts, *, prefix=()):
    shift = consensus(starts, tracks)
    if shift is None:
        if any(estimate(starts, t.starts) is not None for t in tracks):
            raise ReviewRequiredError("Only one or conflicting dialogue references")
        return None
    if abs(shift) < 1000:
        raise ReviewRequiredError("Already near embedded dialogue")
    output = retime(data, fmt, shift, duration, prefix=prefix)
    result = dialogue_starts(output)
    residual = consensus(result, tracks) if result else None
    if residual is None or abs(residual) > 150:
        raise ReviewRequiredError("Cannot verify corrected alignment")
    return output, shift


def rescue(path, video):
    from subtitle_plausibility import video_duration_s

    started = monotonic()
    file = Path(path)
    if (
        not file.is_file()
        or file.is_symlink()
        or file.suffix.lower() not in (".srt", ".ass")
        or file.stat().st_size > 8 * 1024**2
    ):
        return False
    data = file.read_bytes()
    stamp = agreement_tracks.video_stamp(video)
    tracks, pending = agreement_tracks.embedded_tracks(video, [6])
    if pending:
        raise ReferencePendingError("Reference scan incomplete")
    if not tracks:
        return False
    proposal = plan(data, file.suffix[1:].lower(), tracks, video_duration_s(video))
    if not proposal:
        return False
    _publish(path, video, data, stamp, proposal, started)
    return True


def resolve_rejected_scale(path, video, data, stamp, threshold, *, speech, started):
    """Check the original timeline independently of the rejected tool output.

    Return the applied offset and its undo point, or (0, None) for a confirmed match.
    A clock estimate is not evidence that the file belongs to another episode.
    """
    from services.sync_evidence import check_shift
    from services.sync_write import read_source
    from subtitle_plausibility import video_duration_s

    file = Path(path)

    def verify_inputs():
        if not stamp or stamp != agreement_tracks.video_stamp(video) or read_source(file) != data:
            raise ReviewRequiredError("Video or subtitle changed during sync")

    verify_inputs()
    tracks, pending = agreement_tracks.embedded_tracks(video, [6])
    if pending:
        raise ReferencePendingError("Reference scan incomplete")
    starts = dialogue_starts(data)
    if not starts or not 1 <= len(tracks) <= 8:
        raise ReviewRequiredError("No reliable dialogue comparison")
    kinds = _check_timelines(starts, tracks)
    verify_inputs()
    if kinds == {"aligned"}:
        check_shift(path, speech, 0)
        verify_inputs()
        return 0, None
    if kinds != {"offset"}:
        raise ReviewRequiredError("Inconclusive embedded dialogue timing")
    proposal = _offset_plan(data, file.suffix[1:].lower(), tracks, video_duration_s(video), starts)
    if not proposal or abs(proposal[1]) > threshold:
        raise ReviewRequiredError("Cannot verify a safe offset")
    check_shift(path, speech, proposal[1])
    backup = _publish(path, video, data, stamp, proposal, started)
    return proposal[1], backup


def _publish(path, video, data, stamp, proposal, started):
    from config import get_settings
    from db.quality import is_user_modified
    from services.foreign_tracks.sidecars import carry_origin_after_rewrite, vouch_before_rewrite
    from services.sync_engines.events import write_sync_job_run
    from services.sync_write import publish

    def guard():
        # A verified timing problem is not evidence of a wrong episode, even
        # when writes are disabled. Recheck consent inside the write lock.
        if not getattr(get_settings(), "auto_sync_reference_repair", False):
            raise ReviewRequiredError("Verified timing correction needs approval")
        if not stamp or stamp != agreement_tracks.video_stamp(video) or is_user_modified(path):
            raise ReviewRequiredError("Changed video or protected subtitle")

    output, shift = proposal
    vouch = vouch_before_rewrite(path)
    try:
        backup = publish(path, data, output, guard=guard)
    except RuntimeError as exc:
        raise ReviewRequiredError("Cannot verify original or backup") from exc
    carry_origin_after_rewrite(vouch)
    elapsed = int((monotonic() - started) * 1000)
    write_sync_job_run(
        "reference",
        "ok",
        shift,
        elapsed,
        path,
        video,
        "verified_embedded_dialogue",
        backup_path=backup,
    )
    return backup
