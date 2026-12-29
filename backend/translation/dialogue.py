"""Conservative checks for dialogue returned by an EN → DE translator."""

import re

from ass_lexer import ASSNeedsReviewError, align_break_spelling, validate_translation

_BREAK = re.compile(r"\\[Nn]")
_ENGLISH = frozenset(
    [
        "the",
        "you",
        "they",
        "your",
        "we're",
        "i'm",
        "don't",
        "what",
        "why",
        "how",
        "have",
        "has",
        "are",
        "was",
        "were",
        "and",
        "this",
        "that",
        "with",
        "will",
        "would",
        "should",
        "can",
        "could",
        "not",
        "it's",
        "there",
        "she",
        "he",
        "from",
        "his",
        "her",
        "for",
        "about",
        "when",
        "where",
        "just",
        "want",
        "like",
        "but",
        "know",
        "here",
        "we",
        "did",
        "do",
    ]
)
_WORD = re.compile(r"[\w']+")


def plain_dialogue(line: str) -> str:
    """Hide a wrapping hint from the model. Preserve turns and complex layout."""
    if len(_BREAK.findall(line)) != 1 or re.search(r"\\[Nn]\s*[-–—]", line):
        return line
    return " ".join(part.strip() for part in _BREAK.split(line)).strip()


def copied_dialogue(src, out, source_lang, target_lang):
    """Flag a full copied sentence or a substantial English fragment, not a name."""
    if source_lang != "en" or target_lang != "de" or not isinstance(out, str) or not src:
        return False

    def words(text):
        return _WORD.findall(_BREAK.sub(" ", text).lower().replace("’", "'"))

    original, answer = words(src), words(out)
    if original == answer and len(original) >= 4 and len(_ENGLISH.intersection(original)) >= 2:
        return True
    if len(answer) < 6:
        return False
    # Check shared runs in linear time, even on a long damaged subtitle.
    spans = {tuple(original[i : i + 6]) for i in range(len(original) - 5)}
    return any(
        tuple(answer[i : i + 6]) in spans and len(_ENGLISH.intersection(answer[i : i + 6])) >= 2
        for i in range(len(answer) - 5)
    )


def needs_retry(src, out, source_lang, target_lang):
    if copied_dialogue(src, out, source_lang, target_lang):
        return True
    if isinstance(out, str) and "\\" in out:
        try:
            validate_translation(src, align_break_spelling(src, out))
        except ASSNeedsReviewError:
            return True
    return False


def copied_events(subs, indices, sources, answers, source_lang, target_lang, rejected=(), kept=()):
    """Expose residual echoes in the existing partial-translation activity entry."""
    excluded = {e["index"] for e in rejected}
    events = []
    for position, (i, src, answer) in enumerate(zip(indices, sources, answers)):
        if i in excluded:
            continue
        if position in kept:
            reason = "no usable answer from the translation model"
        elif copied_dialogue(src, answer, source_lang, target_lang):
            reason = "possible untranslated English dialogue"
        else:
            continue
        event = subs.events[i]
        events.append(
            dict(
                index=i,
                start_ms=int(event.start),
                end_ms=int(event.end),
                text=src[:120],
                reason=reason,
            )
        )
    return events
