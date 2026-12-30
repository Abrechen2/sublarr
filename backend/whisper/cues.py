"""Display timing for newly recognised speech. Never retime existing subtitles."""

import math
from unicodedata import east_asian_width

from pysubs2 import SSAEvent

PAUSE_MS = 850
SPLIT_MS = 6500
MAX_AUTO_MS = 10000
# A stray stretched cue is repairable. Longer than one decoder window, or more
# than one cue in this many, means the timing as a whole cannot be trusted.
MAX_REPAIR_MS = 30000
CUES_PER_REPAIR = 50
MIN_READING_MS = 800
MAX_HOLD_MS = 1100


def _width(text: str) -> int:
    return sum(2 if east_asian_width(c) in {"W", "F"} else 1 for c in text)


def segment_cues(segment, duration_ms: int) -> list[SSAEvent]:
    """Cut on the original timeline after VAD restores removed silence.

    Word text retains the model's exact spaces and punctuation. A zero-length
    token can be attached to a neighbour for display, but never becomes a
    speech anchor. Unknown or inconsistent alignment keeps the original cue.
    """
    original = SSAEvent(
        start=round(segment.start * 1000), end=round(segment.end * 1000), text=segment.text
    )
    words = getattr(segment, "words", None)
    if not words or "".join(w.word for w in words).strip() != original.text.strip():
        return [original]
    cues = []
    start = end = 0
    parts: list[str] = []
    for word in words:
        if (
            not all(
                isinstance(t, (int, float)) and math.isfinite(t)
                for t in (word.start, word.end, word.probability)
            )
            or not 0 <= word.probability <= 1
        ):
            return [original]
        left, right = round(word.start * 1000), round(word.end * 1000)
        if left < end or right < left or (duration_ms and right > duration_ms):
            return [original]
        # Cut *before* zero-length tokens following silence. They belong
        # with the next audible word, not the preceding scene.
        if parts and end > start and (left - end >= PAUSE_MS or right - start > SPLIT_MS):
            text = "".join(parts)
            if text.strip():
                cues.append(SSAEvent(start=start, end=end, text=text))
            parts = []
        if not parts or start == end:
            start = left
        parts.append(word.word)
        end = right
    text = "".join(parts)
    if text.strip():
        if end <= start:
            if cues and not any(ch.isalnum() for ch in text):
                cues[-1].text += text
                return cues
            return [original]
        cues.append(SSAEvent(start=start, end=end, text=text))
    return cues or [original]


def join_fragments(cues: list[SSAEvent]) -> list[SSAEvent]:
    """Avoid flashing an unfinished syllable or phrase beside continuous speech."""
    output: list[SSAEvent] = []
    for cue in cues:
        if output and cue.text.strip():
            prev = output[-1]
            if (
                0 <= cue.start - prev.end <= 120
                and min(prev.duration, cue.duration) < 650
                and cue.end - prev.start <= SPLIT_MS
                and not prev.text.rstrip().endswith((".", "!", "?", "。", "！", "？", "…", "؟"))
                and not cue.text.lstrip().startswith(("-", "–", "—"))
                and _width(prev.text) + _width(cue.text) < 84
            ):
                # The tokenizer retains leading blanks, including in scripts
                # where a space carries meaning. Never invent or remove one.
                prev.text += cue.text
                prev.end = cue.end
                continue
        if cue.text.strip():
            output.append(cue)
    return output


def cap_long_cues(cues: list[SSAEvent]) -> bool:
    """Shorten isolated over-long cues in place. Text and onsets stay as they are.

    Returns whether anything changed; raises before changing anything when the
    over-long cues are too long or too many to be outliers.
    """
    long = [c for c in cues if c.duration > MAX_AUTO_MS]
    if len(long) > max(1, len(cues) // CUES_PER_REPAIR) or any(
        c.duration > MAX_REPAIR_MS for c in long
    ):
        raise ValueError("Unreliable speech timing. Review the transcript in Studio.")
    for cue in long:
        cue.end = cue.start + MAX_AUTO_MS
    return bool(long)


def reading_limits(cues: list[SSAEvent], duration_ms: int) -> tuple[int, ...]:
    """Absolute deadlines from speech, shared by source and translation."""
    return tuple(
        min(duration_ms, c.end + MAX_HOLD_MS) if duration_ms else c.end + MAX_HOLD_MS for c in cues
    )


def add_reading_time(
    cues: list[SSAEvent], limits: tuple[int, ...], *, adjust_start: bool = False
) -> None:
    """Let speech drafts use free time up to 20 display columns per second.

    Only adjust the speech onset in the first pass, and by at most 200 ms.
    The translation pass can use more trailing space, never move the onset again.
    """
    if len(cues) != len(limits):
        raise ValueError("Transcript and timing count mismatch")
    for i, cue in enumerate(cues):
        limit = min(cues[i + 1].start, limits[i]) if i + 1 < len(cues) else limits[i]
        if limit < cue.end or cue.end <= cue.start:
            continue
        need = min(SPLIT_MS, max(MIN_READING_MS, _width(cue.plaintext) * 50))
        cue.end = max(cue.end, min(limit, cue.start + need))
        if (
            adjust_start
            and cue.duration < need
            and i + 1 < len(cues)
            and cue.end == cues[i + 1].start
        ):
            previous_end = cues[i - 1].end if i else 0
            cue.start -= min(200, need - cue.duration, max(0, cue.start - previous_end))
