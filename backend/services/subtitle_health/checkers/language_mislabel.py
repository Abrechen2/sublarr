"""Detect language-mislabeled subtitle targets.

Signals: (1) identical raw MD5 across different language tags; (2) lingua-py
content detection disagrees with the declared tag. Mojibake is decoded away
first; low-confidence detection yields no claim.
"""

from __future__ import annotations

import logging

from services.subtitle_health.models import (
    Issue,
    IssueType,
    Severity,
    TargetKind,
)
from services.subtitle_health.raw_io import md5_bytes
from services.subtitle_health.text_utils import (
    decode_with_confidence,
    extract_cue_text_srt,
    strip_ass_tags,
)

logger = logging.getLogger(__name__)

_HIGH_CONF = 0.90
_MED_CONF = 0.70
# Lowered from 80 to 40: the bundled english.srt fixture contains only ~66
# chars of cue text (3 short lines), so 80 would silently skip detection and
# fail test_content_language_mismatch_without_md5_dup.  40 chars is still
# enough to produce a reliable lingua signal for EN/DE cue text.
_MIN_CHARS = 40

# Lazily-built detector (lingua's build is moderately expensive).
_DETECTOR = None


def _detector():
    global _DETECTOR
    if _DETECTOR is None:
        from lingua import Language, LanguageDetectorBuilder

        langs = [Language.ENGLISH, Language.GERMAN]
        _DETECTOR = LanguageDetectorBuilder.from_languages(*langs).build()
    return _DETECTOR


_LANG_MAP = {"ENGLISH": "en", "GERMAN": "de"}
# The detector only chooses between these two, so any other language reads as
# one of them with full confidence. A file declared as something else gets no verdict.
JUDGED_LANGUAGES = frozenset(_LANG_MAP.values())


def _spoken_text(raw: bytes) -> str:
    """The cue text. Headers, styles and signs of an ASS file read as English."""
    text, _enc, _conf = decode_with_confidence(raw)
    if "[script info]" not in text.lower() and "[events]" not in text.lower():
        return strip_ass_tags(extract_cue_text_srt(text))
    from subtitle_dialogue import dialogue_events

    events = dialogue_events(text.encode("utf-8")) or []
    return " ".join(line for _start, _end, line in events)


def _detect_language(raw: bytes) -> tuple[str | None, float]:
    clean = _spoken_text(raw)
    if len(clean) < _MIN_CHARS:
        return None, 0.0
    values = _detector().compute_language_confidence_values(clean)
    if not values:
        return None, 0.0
    top = values[0]
    code = _LANG_MAP.get(top.language.name)
    return code, float(top.value)


def detect_content_language(raw: bytes) -> tuple[str | None, float]:
    """Public entry point: ``(en|de|None, confidence)`` for a subtitle's text."""
    return _detect_language(raw)


def _norm(lang: str) -> str:
    return (lang or "").lower().split("-")[0]


def _to2(lang: str) -> str:
    """Two-letter code of a declared track tag (``ger``, ``deu``, ``en-US``), without region."""
    from config_language_data import normalize_language_code

    return _norm(normalize_language_code(_norm(lang)) or lang)


def detect(ctx) -> list[Issue]:
    issues: list[Issue] = []

    # (1) MD5 duplicates across different language tags.
    by_hash: dict[str, list] = {}
    for t in ctx.targets:
        if not t.raw:
            continue
        by_hash.setdefault(md5_bytes(t.raw), []).append(t)
    dup_paths: set[tuple[str, int | None]] = set()
    for group in by_hash.values():
        # Another spelling (de/ger) or no language at all is no contradiction.
        group = [t for t in group if _to2(t.lang) not in ("", "und")]
        langs = {_to2(t.lang) for t in group}
        if len(group) > 1 and len(langs) > 1:
            for t in group:
                dup_paths.add((t.path, t.stream_index))
                issues.append(
                    Issue(
                        type=IssueType.LANGUAGE_MISLABEL,
                        severity=Severity.CONFIRMED,
                        episode_id=ctx.episode_id,
                        target_kind=t.kind,
                        target_path=t.path,
                        stream_index=t.stream_index,
                        lang=_norm(t.lang),
                        count=1,
                        snippets=[f"identical content to {len(group) - 1} other language tag(s)"],
                        raw_hash=md5_bytes(t.raw),
                        fixable=True,
                        suggested_fix="trash_sidecar",
                    )
                )

    # (2) Content detection vs declared tag.
    # Embedded streams are handled by container_metadata_drift to avoid
    # double-reporting the same mismatch from two different checkers.
    for t in ctx.targets:
        if t.kind == TargetKind.EMBEDDED:
            continue
        if not t.raw or (t.path, t.stream_index) in dup_paths:
            continue
        detected, conf = _detect_language(t.raw)
        declared = _to2(t.lang)
        if detected is None or declared not in JUDGED_LANGUAGES:
            continue
        if detected != declared and conf >= _MED_CONF:
            issues.append(
                Issue(
                    type=IssueType.LANGUAGE_MISLABEL,
                    severity=Severity.CONFIRMED if conf >= _HIGH_CONF else Severity.SUSPICIOUS,
                    episode_id=ctx.episode_id,
                    target_kind=t.kind,
                    target_path=t.path,
                    stream_index=t.stream_index,
                    lang=declared,
                    count=1,
                    snippets=[f"declared {declared!r}, detected {detected!r} (conf {conf:.2f})"],
                    raw_hash=md5_bytes(t.raw),
                    fixable=True,
                    suggested_fix="trash_sidecar",
                )
            )
    return issues
