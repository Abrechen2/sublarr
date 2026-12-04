"""Optional text tiebreaker for borderline language-agreement findings.

The audit judges two tracks of one video by their timing alone, which needs no
knowledge of any language. A different cut or a constant offset can leave the timing
ambiguous. For those borderline findings only, and only when the request asks for it,
the first few dialogue lines of side A are translated into side B's language with the
configured translation backend and compared with the first lines of side B.

Nothing here is language specific: no tokenising, no stop words; the comparison is a
character-level similarity, so any pair of languages (ja + fr, pt-BR + zh, ...) works.
It is never the primary signal: it annotates findings, it neither adds nor removes
them. One request checks at most ``MAX_CHECKS`` findings; results are cached per
(path, mtime) of both sides. Without a backend the finding says ``unavailable``.
"""

from __future__ import annotations

import difflib
import logging
import os
import threading
from dataclasses import replace

logger = logging.getLogger(__name__)

#: Dialogue lines translated per check.
MAX_LINES = 5
#: Findings checked per request; the rest says ``skipped``.
MAX_CHECKS = 10
#: Side B is searched in this many times MAX_LINES of its first lines (cuts differ).
_WINDOW_FACTOR = 4
#: Timing lifts in this band, or a constant offset, make a finding borderline.
BORDERLINE_FROM = 0.05
#: Mean best-match similarity from which two sides count as the same dialogue.
SIMILAR_FROM = 0.5
_CACHE_LIMIT = 5000

_cache: dict[tuple, dict] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def is_borderline(finding) -> bool:
    """Timing alone is ambiguous: a constant offset, or a lift just under the threshold.

    A finding the evidence has named (``kind``) is only ambiguous when it is a shift:
    its lift is the one at the best offset, and near zero means other content.
    """
    from services.language_agreement_audit import MIN_LIFT

    if finding.offset_s is not None:
        return True
    return not finding.kind and BORDERLINE_FROM <= finding.lift < MIN_LIFT


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def text_similarity(lines: list[str], others: list[str]) -> float:
    """Mean over ``lines`` of the best character-level match among ``others``, 0..1."""
    lines = [_norm(x) for x in lines if x.strip()]
    others = [_norm(x) for x in others if x.strip()]
    if not lines or not others:
        return 0.0
    total = 0.0
    for line in lines:
        total += max(difflib.SequenceMatcher(None, line, other).ratio() for other in others)
    return total / len(lines)


def default_translator(lines: list[str], source_lang: str, target_lang: str) -> list[str] | None:
    """Translate with the configured backend chain; None when none is usable."""
    try:
        from translation import get_translation_manager
        from translator._helpers import _resolve_backend_for_context

        _primary, chain = _resolve_backend_for_context(None, target_lang)
        result = get_translation_manager().translate_with_fallback(
            lines, source_lang, target_lang, chain
        )
    except Exception as exc:  # noqa: BLE001 — no backend is a reportable state, not an error
        logger.debug("agreement text check: no translation: %s", exc)
        return None
    if not result.success or len(result.translated_lines) != len(lines):
        return None
    return list(result.translated_lines)


def _stamp(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _sidecar_head(path: str, count: int) -> list[str]:
    from subtitle_dialogue import dialogue_events

    try:
        with open(path, "rb") as fh:
            events = dialogue_events(fh.read()) or []
    except OSError:
        return []
    return [e[2] for e in events[:count]]


def _side_b_head(finding, count: int) -> list[str]:
    if finding.source_b == "embedded":
        from services.language_agreement_audit import embedded_head

        return embedded_head(finding.video, finding.stream_b or 0)[:count]
    return _sidecar_head(finding.sidecar_b, count)


def _cache_key(finding) -> tuple | None:
    a = _stamp(finding.sidecar_a)
    if finding.source_b == "embedded":
        b = _stamp(finding.video)
        b_id = f"{finding.video}#{finding.stream_b}"
    else:
        b = _stamp(finding.sidecar_b)
        b_id = finding.sidecar_b
    if a is None or b is None:
        return None
    return (finding.sidecar_a, a, b_id, b, finding.language_a, finding.language_b)


_UNAVAILABLE = {"status": "unavailable", "similarity": None}


def _check(finding, translate) -> dict:
    head_a = _sidecar_head(finding.sidecar_a, MAX_LINES)
    head_b = _side_b_head(finding, MAX_LINES * _WINDOW_FACTOR)
    if not head_a or not head_b:
        return dict(_UNAVAILABLE)
    translated = translate(head_a, finding.language_a, finding.language_b)
    if not translated:
        return dict(_UNAVAILABLE)
    similarity = round(text_similarity(translated, head_b), 3)
    status = "similar" if similarity >= SIMILAR_FROM else "different"
    return {"status": status, "similarity": similarity}


def annotate(findings: list, *, max_checks: int | None = None, translate=None) -> list:
    """The findings, the borderline ones carrying a ``text_check`` verdict."""
    translate = translate or default_translator
    budget = MAX_CHECKS if max_checks is None else max_checks
    out = []
    for finding in findings:
        if not is_borderline(finding):
            out.append(finding)
            continue
        key = _cache_key(finding)
        with _cache_lock:
            verdict = _cache.get(key) if key else None
        if verdict is None:
            if budget <= 0:
                out.append(replace(finding, text_check={"status": "skipped", "similarity": None}))
                continue
            budget -= 1
            try:
                verdict = _check(finding, translate)
            except Exception as exc:  # noqa: BLE001 — the timing verdict stands without it
                logger.debug("agreement text check failed for %s: %s", finding.video, exc)
                verdict = dict(_UNAVAILABLE)
            if key and verdict["status"] != "unavailable":
                with _cache_lock:
                    if len(_cache) >= _CACHE_LIMIT:
                        _cache.clear()
                    _cache[key] = verdict
        out.append(replace(finding, text_check=verdict))
    return out
