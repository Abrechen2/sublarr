"""Estimate a constant offset from the selected audio and draft timings only."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pysubs2


def estimate(media: Path, audio: int, rows, limit_ms: int):
    from security_utils import safe_subprocess_arg
    from services.sync_engines.concurrency import nice_prefix
    from services.sync_preview import _locked_subprocess, _parse_ffsubsync_shift

    if not isinstance(rows, list) or not 5 <= len(rows) <= 10000:
        raise ValueError("Invalid number of cues")
    subs = pysubs2.SSAFile()
    for pair in rows:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(type(v) is int for v in pair)
            or not 0 <= pair[0] < pair[1] <= 86_400_000
        ):
            raise ValueError("Invalid cue")
        subs.append(pysubs2.SSAEvent(start=pair[0], end=pair[1], text="Speech"))
    subs.sort()
    with TemporaryDirectory(prefix="studio-timing-") as work:
        source = Path(work, "source.srt")
        subs.save(str(source))
        result = _locked_subprocess(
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
            120,
        )
        if result.returncode:
            raise RuntimeError("Alignment failed")
        shift = _parse_ffsubsync_shift(result.stderr + result.stdout)
        if shift is None or abs(shift) > limit_ms:
            raise RuntimeError("Unreliable offset")
        return shift
