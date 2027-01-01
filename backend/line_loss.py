"""Would a timing change push subtitle lines out of the video?

A line whose end lands at or before 0 is written as 0-0 and never shown
again: the text is gone, however small the shift. Every manual timing tool
asks here before it writes. A line that only starts before 0 stays visible
and is clamped.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

#: Lines named in an answer; the count covers all of them.
MAX_LISTED = 20


class Line(NamedTuple):
    index: int
    start: int  # ms
    end: int
    text: str


def is_lost(old_start: int, old_end: int, new_start: int, new_end: int) -> bool:
    """A line that was visible and no longer is."""
    was_visible = old_end > max(old_start, 0)
    return was_visible and new_end <= max(new_start, 0)


def retime_events(subs, change: Callable[[], None]) -> list[Line]:
    """Run ``change`` on the events of ``subs`` and clamp the stamps to 0.

    Returns the lines that are lost by it, with their old times. Nothing is
    written here; the caller must not save when the list is not empty.
    """
    before = [(event.start, event.end) for event in subs.events]
    change()
    lost = []
    index = -1
    for event, (start, end) in zip(subs.events, before, strict=True):
        if not event.is_comment:
            index += 1
            if is_lost(start, end, event.start, event.end):
                lost.append(Line(index, start, end, event.plaintext[:60]))
        event.start = max(event.start, 0)
        event.end = max(event.end, 0)
    return lost


def describe(lost: list[Line]) -> dict:
    return {"lost_count": len(lost), "lost_lines": [line._asdict() for line in lost[:MAX_LISTED]]}


def refusal(lost: list[Line]) -> dict:
    """Body of the 422 answer: nothing was changed."""
    return {
        "error": f"{len(lost)} subtitle line(s) would end before the start of the video "
        "and be lost. Nothing was changed.",
        "code": "LINES_LOST",
        **describe(lost),
    }
