"""Sign and on-screen-text cues inside a full SRT (Leadale, 2026-12-06).

A fansub's signs ("Sakai", "Item-Box", "Freundeliste") that were converted into a full SRT
sit between the dialogue as cues of their own. A sign stays on screen for seconds while
people talk, so its cue overlaps the dialogue and, in a conversation, hides it. The dialogue
is all there; only these cues have to go.

A cue is a sign candidate when it

* is short and shaped like a label: one to four words, a capital letter or digit first, no
  sentence punctuation at the end, no dialogue dash, not a bare interjection, and
* overlaps in time a cue that holds more words (the speech it is shown over).

``sure`` candidates are the ones with a second signal: the same text again in the file, a
sign that spans several speech cues, or a label pattern (``Name: value``, ``Lv. 392``).
Everything else is ``likely`` and is only offered, never taken without a look. A file where
too many cues look like signs is left alone: that is not a few signs between dialogue.

Pure functions; the SRT text is rewritten block by block so nothing else in the file changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A cue longer than this is no label.
MAX_WORDS = 4
MAX_CHARS = 40
#: Overlap below this is a hand-off between two speakers, not a sign shown over speech.
MIN_OVERLAP_MS = 150
#: More than this share of the cues flagged: the file is not "dialogue plus a few signs".
MAX_SHARE = 0.10
#: Fewer cues than this: too little text to judge.
MIN_CUES = 40

#: A sign shown this long at this reading speed (characters per second) cannot be read as
#: speech; a second, independent signal.
SLOW_MIN_MS = 2500
SLOW_MAX_CPS = 3.0
#: Points a candidate needs for ``strong``; a label pattern is worth two, every other signal one.
STRONG_POINTS = 2
#: Bare interjections and answers: short, capitalised, and often spoken over another line.
INTERJECTIONS = frozenset(
    (
        "ja",
        "nein",
        "na",
        "hm",
        "hmm",
        "hmmm",
        "ah",
        "aha",
        "oh",
        "ooh",
        "och",
        "ach",
        "äh",
        "ähm",
        "hä",
        "he",
        "hey",
        "ha",
        "haha",
        "hu",
        "huh",
        "nun",
        "was",
        "wie",
        "wer",
        "wo",
        "warum",
        "hallo",
        "danke",
        "bitte",
        "gut",
        "ok",
        "okay",
        "genau",
        "stimmt",
        "klar",
        "doch",
        "gern",
        "gerne",
        "los",
        "komm",
        "warte",
        "halt",
        "moment",
        "sorry",
        "yes",
        "no",
        "yeah",
        "yep",
        "nope",
        "what",
        "why",
        "who",
        "well",
        "hello",
        "hi",
        "thanks",
        "please",
        "right",
        "sure",
        "wait",
        "stop",
        "come",
        "go",
        "uh",
        "um",
        "oops",
        "whoa",
        "wow",
        "hah",
    )
)

#: Fansub credits, episode cards and previews: on-screen text, but no sign hiding speech.
_CARD = re.compile(
    r"^(?:(?:folge|episode|ep\.?|teil|kapitel|part|chapter)\s*\d+\b.*|vorschau|preview|"
    r"n[äa]chstes mal|next (?:time|episode)|[üu]bersetzung\b.*|spotting\b.*|"
    r"projektleitung\b.*|qualit[äa]tskontrolle\b.*|untertitel\b.*|subtitles?\b.*|"
    r"timing\b.*|typesetting\b.*|korrektur\b.*|synchron\b.*|"
    r"(?:[A-Za-zÄÖÜäöüß ]+)?(?:titel|title)\b.*)$",
    re.IGNORECASE,
)
#: A name with an honorific is as often a call ("Higa-san!") as a name card.
_HONORIFIC = re.compile(r"-(?:san|chan|kun|sama|senpai|sensei|dono|tan)\b", re.IGNORECASE)
_TIME = re.compile(
    r"^(\d+):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_TAGS = re.compile(r"<[^>]*>|\{[^}]*\}")
_END_PUNCT = ".!?…,;»«\"'“”„‚‘’-–—:"


@dataclass(frozen=True)
class SrtCue:
    """One block of an SRT: its position in the file, timing and plain text."""

    position: int
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class SignCue:
    position: int
    start_ms: int
    end_ms: int
    text: str
    confidence: str  # "strong" | "possible"
    reason: str  # the signals, joined by "+"
    under: str = ""  # the speech shown at the same time, for the reviewer
    confirmed: bool = False  # the fansub's own ASS typesets this cue as a sign

    def as_dict(self) -> dict:
        return {
            "position": self.position,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "confidence": self.confidence,
            "reason": self.reason,
            "under": self.under,
            "confirmed": self.confirmed,
        }


def _ms(h: str, m: str, s: str, frac: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0")[:3])


def _blocks(text: str) -> list[list[str]]:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    return [b.split("\n") for b in re.split(r"\n{2,}", text.strip("\n")) if b.strip()]


def parse_srt(text: str) -> list[SrtCue]:
    """The cues of an SRT; a block without a timing line is skipped."""
    cues: list[SrtCue] = []
    for position, lines in enumerate(_blocks(text)):
        for at, line in enumerate(lines[:2]):
            match = _TIME.match(line.strip())
            if match:
                g = match.groups()
                body = " ".join(lines[at + 1 :])
                plain = " ".join(_TAGS.sub("", body).split())
                cues.append(SrtCue(position, _ms(*g[:4]), _ms(*g[4:]), plain))
                break
    return cues


_DRAWING_TOKEN = re.compile(r"^(?:-?\d+(?:\.\d+)?|[mnlbspc])$")


def is_drawing(text: str) -> bool:
    """Whether the cue is an ASS vector drawing that the conversion left as text.

    ``m 0 0 l 144 0 l 144 122 l 0 122`` is geometry, never speech and never a sign to read.
    """
    tokens = text.split()
    if len(tokens) < 6 or tokens[0] not in ("m", "n"):
        return False
    return (
        all(_DRAWING_TOKEN.match(t) for t in tokens)
        and sum(t[0] in "-0123456789" for t in tokens) >= 4
    )


def _words(text: str) -> list[str]:
    return text.split()


def _label_shape(text: str) -> bool:
    words = _words(text)
    if not 1 <= len(words) <= MAX_WORDS or len(text) > MAX_CHARS:
        return False
    if text[0] in "-–—" or text[-1] in _END_PUNCT:
        return False
    if not (text[0].isupper() or text[0].isdigit()):
        return False
    return not (len(words) == 1 and text.lower().strip(_END_PUNCT) in INTERJECTIONS)


def _overlap(a: SrtCue, b: SrtCue) -> int:
    return min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms)


def _is_label_pattern(text: str) -> bool:
    return ": " in text or bool(re.search(r"\b(Lv|Lvl|Level|Stufe|HP|MP)\.?\s*\d", text))


def _speech_over(cue: SrtCue, ordered: list[SrtCue]) -> list[SrtCue]:
    """The cues with more words than ``cue`` that it overlaps for a while."""
    over = []
    for other in ordered:
        if other.start_ms >= cue.end_ms:
            break
        if (
            other is cue
            or len(_words(other.text)) <= len(_words(cue.text))
            or is_drawing(other.text)
        ):
            continue
        if _overlap(cue, other) >= MIN_OVERLAP_MS:
            over.append(other)
    return over


def find_sign_cues(
    cues: list[SrtCue], keep: frozenset[str] = frozenset(), witness=None
) -> list[SignCue]:
    """The cues that may be signs, by position. Empty for an odd file.

    ``strong`` needs two signals (a label pattern counts twice); ``possible`` is one. Texts
    in ``keep`` (case-folded) are never taken for signs. ``witness`` (a fitted
    ``ass_sign_witness.Witness``) turns a candidate the fansub's ASS typesets as a sign into
    a confirmed ``strong`` one, and one it typesets as dialogue into ``possible``.
    """
    if len(cues) < MIN_CUES:
        return []
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.end_ms))
    drawings = [
        SignCue(c.position, c.start_ms, c.end_ms, c.text[:80], "strong", "drawing", "", True)
        for c in cues
        if is_drawing(c.text) and c.text.casefold() not in keep
    ]
    found: list[tuple[SrtCue, list[SrtCue]]] = []
    for cue in cues:
        if is_drawing(cue.text):
            continue
        if cue.end_ms <= cue.start_ms or not _label_shape(cue.text) or _CARD.match(cue.text):
            continue
        if cue.text.casefold() in keep:
            continue
        over = _speech_over(cue, ordered)
        if over:
            found.append((cue, over))
    if len(found) > max(3, int(len(cues) * MAX_SHARE)):
        return sorted(drawings, key=lambda s: s.position)
    repeats: dict[str, int] = {}
    for cue, _over in found:
        key = cue.text.casefold()
        repeats[key] = repeats.get(key, 0) + 1
    signs: list[SignCue] = []
    for cue, over in found:
        signals: list[str] = []
        points = 0
        if repeats[cue.text.casefold()] >= 2:
            signals.append("repeated")
            points += 1
        if len(over) >= 2:
            signals.append("spans_speech")
            points += 1
        if _is_label_pattern(cue.text):
            signals.append("label")
            points += 2
        duration = cue.end_ms - cue.start_ms
        if duration >= SLOW_MIN_MS and len(cue.text) / (duration / 1000) <= SLOW_MAX_CPS:
            signals.append("slow")
            points += 1
        # Ambiguous with speech (council review of a real library, 2026-12-06): a word the
        # overlapping line says itself is emphasis or a lyric, a name with an honorific a call.
        echoed = any(cue.text.casefold() in o.text.casefold() for o in over)
        called = bool(_HONORIFIC.search(cue.text))
        verdict = witness.verdict(cue) if witness is not None else None
        confirmed = verdict == "sign"
        strong = (points >= STRONG_POINTS and not echoed and not called) or confirmed
        if verdict == "dialogue":
            strong = False
            signals.append("ass_dialogue")
        if confirmed:
            signals.append("ass_sign")
        if echoed:
            signals.append("echoes_speech")
        if called:
            signals.append("honorific")
        under = " / ".join(o.text for o in over[:2])
        signs.append(
            SignCue(
                cue.position,
                cue.start_ms,
                cue.end_ms,
                cue.text,
                "strong" if strong else "possible",
                "+".join(signals) or "over_speech",
                under[:160],
                confirmed,
            )
        )
    return sorted(signs + drawings, key=lambda s: s.position)


def remove_cues(text: str, positions: set[int]) -> str:
    """The SRT without the blocks at ``positions``, numbered 1..n again; the rest is verbatim."""
    crlf = "\r\n" in text
    bom = text.startswith("﻿")
    kept: list[str] = []
    number = 0
    for position, lines in enumerate(_blocks(text)):
        if position in positions:
            continue
        number += 1
        lines = list(lines)
        if lines and lines[0].strip().isdigit():
            lines[0] = str(number)
        kept.append("\n".join(lines))
    out = "\n\n".join(kept) + "\n\n"
    if crlf:
        out = out.replace("\n", "\r\n")
    return ("﻿" if bom else "") + out
