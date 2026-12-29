"""One global shift must not move a part of the episode that was already right."""

import random

import numpy as np
import pytest

from services.sync_evidence import check_shift
from services.video_sync import SyncSanityThresholdError


def _episode():
    """150 irregular lines and a speech mask that follows them."""
    rng = random.Random(1)
    lines, t = [], 5.0
    for _ in range(150):
        length = rng.uniform(0.8, 3.5)
        lines.append((t, t + length))
        t += length + rng.uniform(0.3, 7.0)
    speech = np.zeros(int((t + 130) * 100), dtype=bool)
    for start, end in lines:
        # Detected speech rarely begins exactly where a line does.
        speech[int((start + rng.uniform(-0.5, 0.5)) * 100) : int(end * 100)] = True
    # Voice detection breaks a line into many short bursts, so there are far
    # more speech onsets than subtitle lines.
    speech &= np.arange(speech.size) % 40 < 30
    # Music and effects trigger it as well, about once a second.
    for _ in range(int(t)):
        at = rng.randrange(speech.size - 10)
        speech[at : at + 10] = True
    return lines, speech


def _write(path, lines):
    def stamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    path.write_text(
        "".join(
            f"{i}\n{stamp(a)} --> {stamp(b)}\nLine {i}\n\n" for i, (a, b) in enumerate(lines, 1)
        )
    )
    return str(path)


def _moved(lines, seconds, where):
    return [(a + seconds, b + seconds) if where(i) else (a, b) for i, (a, b) in enumerate(lines)]


@pytest.mark.parametrize("delay", [0.0, 2.5])
def test_a_shift_that_fits_everywhere_passes(tmp_path, delay):
    lines, speech = _episode()
    path = _write(tmp_path / "a.srt", _moved(lines, delay, lambda i: True))
    check_shift(path, speech, round(-delay * 1000))


@pytest.mark.parametrize(
    "where, shift_ms",
    [
        (lambda i: i >= 75, 0),
        (lambda i: i >= 75, -6000),
        (lambda i: i < 35, 0),
        (lambda i: 50 <= i < 100, 0),
    ],
    ids=["second half", "shift follows second half", "opening", "middle"],
)
def test_a_shift_that_fits_only_part_of_the_file_is_vetoed(tmp_path, where, shift_ms):
    lines, speech = _episode()
    path = _write(tmp_path / "a.srt", _moved(lines, 6.0, where))
    with pytest.raises(SyncSanityThresholdError, match="Timing review required"):
        check_shift(path, speech, shift_ms)


def test_failed_speech_detection_decides_nothing(tmp_path):
    lines, speech = _episode()
    path = _write(tmp_path / "a.srt", _moved(lines, 6.0, lambda i: i >= 75))
    quiet = np.zeros_like(speech)
    quiet[: speech.size // 50] = True
    check_shift(path, quiet, 0)
    check_shift(path, None, 0)
