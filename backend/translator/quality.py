"""Translation quality checking and validation."""

import logging
from dataclasses import dataclass
from unicodedata import east_asian_width

from services.scheduler.cancellation import abort_requested
from translation.dialogue import needs_retry
from translator._helpers import ENGLISH_MARKER_WORDS
from translator.errors import TranslationAbortedError
from translator.output_guard import find_chat_filler, find_script_mismatch

logger = logging.getLogger(__name__)


def _memory_enabled():
    """Whether the translation memory is switched on for this install."""
    try:
        from config import get_settings

        return bool(getattr(get_settings(), "translation_memory_enabled", True))
    except Exception:  # noqa: BLE001 — never let a settings read stop a translation
        logger.debug("could not read translation_memory_enabled", exc_info=True)
        return False


def _copied_script(src, text, source_lang, target_lang):
    """Short verbatim echoes bypass the whole-batch script threshold."""
    if src.strip() != text.strip():
        return False
    from subtitle_script import expected_script, script_mismatch, script_shares

    if not script_mismatch(text, target_lang, min_letters=4):
        return False
    # A third script can legitimately stay verbatim, e.g. Latin credits
    # in a Japanese episode translated to Arabic.
    source_script = expected_script(source_lang)
    counts, letters = script_shares(src)
    return bool(source_script and counts[source_script] > letters / 2)


def reusable_answer(src, text, source_lang, target_lang):
    """Do not promote a bad retry or let it bypass the model on a later job."""
    if not isinstance(text, str) or not text.strip() or any(ch in text for ch in "{}\r\n\0"):
        return False
    if (
        _copied_script(src, text, source_lang, target_lang)
        or needs_retry(src, text, source_lang, target_lang)
        or find_chat_filler([text])
    ):
        return False
    # Short calls like "Hi" -> "Hallo" often expand more than a whole file.
    if len(text) > max(12, 3 * len(src)) and _excessive_length([src], [text]) is not None:
        return False
    return not find_script_mismatch([text], target_lang)


def _remembered_scores(source_lang, target_lang, source_lines, translated_lines):
    """Per line: the score this pass already gave *this* text, or None.

    One query for the whole file — the point is to avoid buying a judgement
    twice, which a per-line database round trip would partly give back.

    A stored score counts only when the remembered translation is the one in
    hand. A score describes a translation, not a source line, so a line the
    model rendered differently this time has to be judged on its own.
    """
    if not _memory_enabled() or not source_lines:
        return [None] * len(source_lines)
    try:
        from db.translation import lookup_quality_scores

        remembered = lookup_quality_scores(source_lang, target_lang, list(source_lines))
    except Exception:  # noqa: BLE001 — the memory is an optimisation, never a gate
        logger.debug("translation memory lookup failed; scoring every line", exc_info=True)
        return [None] * len(source_lines)

    return [
        score
        if score is not None
        and text == current
        and reusable_answer(src, current, source_lang, target_lang)
        else None
        for (text, score), src, current in zip(remembered, source_lines, translated_lines)
    ]


def _remember_score(source_lang, target_lang, source_text, translated_text, score):
    """Persist the pass's verdict on this exact translation."""
    if not _memory_enabled() or not reusable_answer(
        source_text, translated_text, source_lang, target_lang
    ):
        return
    try:
        from db.translation import store_translation_cache

        store_translation_cache(
            source_lang, target_lang, source_text, translated_text, quality_score=score
        )
    except Exception:  # noqa: BLE001 — a memory write must not fail a translation
        logger.debug("could not record the quality score for a line", exc_info=True)


def _evaluate_and_retry_lines(
    source_lines,
    translated_lines,
    source_lang,
    target_lang,
    fallback_chain,
    glossary_entries,
    threshold,
    max_retries,
    kept=frozenset(),
):
    """Evaluate per-line translation quality and retry low-quality lines.

    For each source/translated pair, calls the LLM evaluator to get a 0-100
    score. Lines scoring below threshold are re-translated (same fallback chain)
    up to max_retries times. The best-scoring translation is kept.

    Args:
        source_lines: Original source subtitle lines
        translated_lines: Initial translations (same length)
        source_lang: ISO 639-1 source language code
        target_lang: ISO 639-1 target language code
        fallback_chain: Backend names in priority order
        glossary_entries: Optional glossary for retries
        threshold: Minimum acceptable score (lines below get retried)
        max_retries: Maximum retry attempts per line
        kept: Positions holding the source text for want of an answer; their
            text is never written to the translation memory

    Returns:
        (final_lines: list[str], scores: list[int])
        final_lines -- best translation for each line
        scores -- per-line quality scores (0-100)
    """
    from config import get_settings
    from translation import get_translation_manager

    manager = get_translation_manager()
    settings = get_settings()
    lookback = lookahead = 0
    if getattr(settings, "translation_context_enabled", True):
        # Keep individual corrections small and respect each disabled direction.
        lookback = min(3, getattr(settings, "translation_context_lookback_lines", 10))
        lookahead = min(2, getattr(settings, "translation_context_lookahead_lines", 5))

    final_lines = list(translated_lines)
    scores = []
    remembered = _remembered_scores(source_lang, target_lang, source_lines, translated_lines)
    reused = 0

    for idx, (src, trans) in enumerate(zip(source_lines, translated_lines)):
        # One LLM round trip per line, plus up to two more per weak line, all
        # sequential — for a 600-line subtitle this loop *is* the tick. Without
        # a check here the scheduler's stop request is only seen once the whole
        # file is done: prod 2026-09-17 took 71 minutes to reach its next check
        # point against a 900 s grace.
        if abort_requested():
            raise TranslationAbortedError(
                f"asked to stop after scoring {idx} of {len(source_lines)} line(s); "
                "the batches themselves were written to the translation memory before "
                "this pass, so a re-run starts from them rather than from nothing"
            )

        if remembered[idx] is not None:
            # This exact translation already went through this pass. Asking the
            # model to judge it a second time buys the same answer.
            final_lines[idx] = trans
            scores.append(remembered[idx])
            reused += 1
            continue

        score = manager.evaluate_line_quality(src, trans, source_lang, target_lang, fallback_chain)
        best_trans = trans
        best_score = score

        retry = 0
        while score < threshold and retry < max_retries:
            if abort_requested():
                raise TranslationAbortedError(
                    f"asked to stop while retrying line {idx}; "
                    "the batches themselves were written to the translation memory before "
                    "this pass, so a re-run starts from them rather than from nothing"
                )
            retry += 1
            logger.info(
                "Quality retry %d/%d for line %d (score=%d < threshold=%d)",
                retry,
                max_retries,
                idx,
                score,
                threshold,
            )
            try:
                context = {}
                if lookback and idx:
                    context["lookback"] = source_lines[max(0, idx - lookback) : idx]
                if lookahead and idx + 1 < len(source_lines):
                    context["lookahead"] = source_lines[idx + 1 : idx + 1 + lookahead]
                result = manager.translate_with_fallback(
                    [src], source_lang, target_lang, fallback_chain, glossary_entries, **context
                )
                if result.success and len(result.translated_lines) == 1:
                    new_trans = result.translated_lines[0]
                    if not reusable_answer(src, new_trans, source_lang, target_lang):
                        continue
                    if new_trans == best_trans:
                        break
                    new_score = manager.evaluate_line_quality(
                        src, new_trans, source_lang, target_lang, fallback_chain
                    )
                    if new_score > best_score:
                        best_trans = new_trans
                        best_score = new_score
                    score = new_score
                else:
                    break
            except TranslationAbortedError:
                # A stop request is not a retry failure. Re-raised explicitly
                # so a check added inside this try later cannot be turned into
                # a silent "break" by the handler below.
                raise
            except Exception as exc:
                logger.debug("Quality retry %d failed for line %d: %s", retry, idx, exc)
                break

        final_lines[idx] = best_trans
        scores.append(best_score)
        # The pass has now judged this text. Writing it back is what makes the
        # skip above legitimate: the batch was cached before this pass ran, so
        # without this the memory would keep serving the unchecked line.
        if not (idx in kept and best_trans == src):
            _remember_score(source_lang, target_lang, src, best_trans, best_score)

    if reused:
        logger.info(
            "Quality: reused %d of %d stored verdict(s); %d line(s) scored",
            reused,
            len(source_lines),
            len(source_lines) - reused,
        )

    return final_lines, scores


def _compute_quality_stats(scores, threshold):
    """Compute aggregate quality metrics from per-line scores.

    Args:
        scores: List of per-line quality scores (0-100)
        threshold: Threshold used during evaluation

    Returns:
        Dict with avg_quality, min_quality, low_quality_lines keys.
        Returns empty dict when scores list is empty.
    """
    if not scores:
        return {}
    avg = round(sum(scores) / len(scores), 1)
    low = sum(1 for s in scores if s < threshold)
    return {
        "avg_quality": avg,
        "min_quality": min(scores),
        "low_quality_lines": low,
        "quality_threshold": threshold,
    }


def _write_quality_sidecar(subtitle_path, scores):
    """Write per-line quality scores to a JSON sidecar file.

    The sidecar file is named <subtitle_path>.quality.json and contains
    a JSON array of integer scores in the same order as the subtitle cues.
    Errors are logged but do not interrupt the translation pipeline.

    Args:
        subtitle_path: Absolute path to the translated subtitle file
        scores: Per-line quality scores (0-100) in cue order
    """
    if not scores:
        return
    import json as _json

    sidecar_path = subtitle_path + ".quality.json"
    try:
        with open(sidecar_path, "w", encoding="utf-8") as f:
            _json.dump(scores, f)
        logger.debug("Wrote quality sidecar: %s (%d scores)", sidecar_path, len(scores))
    except Exception as exc:
        logger.warning("Failed to write quality sidecar %s: %s", sidecar_path, exc)


def _check_translation_quality(original_texts, translated_texts):
    """Check translation quality and return warnings.

    Returns list of warning strings (empty if quality seems OK).
    """
    warnings = []

    identical = sum(1 for o, t in zip(original_texts, translated_texts) if o.strip() == t.strip())
    if identical > len(original_texts) * 0.5:
        warnings.append(
            f"{identical}/{len(original_texts)} lines identical to original (possibly untranslated)"
        )

    for i, (orig, trans) in enumerate(zip(original_texts, translated_texts)):
        if len(orig) > 5 and len(trans) > 0:
            ratio = len(trans) / len(orig)
            if ratio < 0.2 or (ratio > 3.0 and _excessive_length([orig], [trans]) is not None):
                warnings.append(f"Line {i}: suspicious length ratio {ratio:.1f}x")
                break  # Only report first occurrence

    # Check for common English words in translation
    if translated_texts:
        sample = " ".join(translated_texts[:20]).lower().split()
        eng_count = sum(1 for w in sample if w in ENGLISH_MARKER_WORDS)
        if len(sample) > 10 and eng_count / len(sample) > 0.3:
            warnings.append(f"High English word ratio in translation ({eng_count}/{len(sample)})")

    return warnings


def _excessive_length(source, target):
    """Return a suspicious expansion ratio, or None.

    Compare display columns only for candidates that cross the cheap character
    limit. Compact scripts may need up to four letters per ideograph/syllable
    when written out. Give that extra column only for characters that actually
    change script, so a name in an otherwise Latin file cannot relax its limit.
    """
    src_len = sum(map(len, source))
    if not src_len or sum(map(len, target)) <= src_len * 1.5:
        return None

    def dimensions(lines):
        columns = compact = 0
        for line in lines:
            for char in line:
                wide = east_asian_width(char) in {"W", "F"}
                columns += 2 if wide else 1
                if (
                    wide
                    and char.isalpha()
                    and (
                        "\u3040" <= char <= "\u30ff"  # kana
                        or "\u3400" <= char <= "\u9fff"  # Han
                        or "\uac00" <= char <= "\ud7a3"  # Hangul
                        or "\uf900" <= char <= "\ufaff"
                        or "\U00020000" <= char <= "\U000323af"
                    )
                ):
                    compact += 1
        return columns, compact

    original, source_compact = dimensions(source)
    translated, target_compact = dimensions(target)
    if translated > original * 1.5 + max(0, source_compact - target_compact):
        return translated / original
    return None


def validate_translation_output(original_texts, translated_texts, format="ass"):
    """Validate translation output for common issues.

    Returns (is_valid, errors) tuple.
    """
    errors = []
    if len(translated_texts) != len(original_texts):
        errors.append(f"Line count mismatch: {len(original_texts)} vs {len(translated_texts)}")
        return False, errors
    ratio = _excessive_length(original_texts, translated_texts)
    if ratio is not None:
        errors.append(f"Output too long: {ratio:.1f}x")
    empty = sum(1 for t in translated_texts if not t.strip())
    if empty > len(translated_texts) * 0.3:
        errors.append(f"Too many empty lines: {empty}/{len(translated_texts)}")
    return len(errors) == 0, errors


def _retry_window(source, answers, gaps):
    """Reuse sound lines, unless a count mismatch makes alignment uncertain."""
    if gaps:
        return [None if index in gaps else answer for index, answer in enumerate(answers)]
    if len(source) == len(answers):
        prior = [
            text if text.strip() and _excessive_length([src], [text]) is None else None
            for src, text in zip(source, answers)
        ]
        if None in prior:
            return prior
    return [None] * len(source)


@dataclass
class ReviewedTranslation:
    lines: list[str]
    backend_name: str
    valid: bool
    warnings: list[str]
    scores: list[int]
    threshold: int
    #: Positions that hold the source text because no usable answer came back.
    kept: frozenset[int] = frozenset()


def translate_and_review(
    lines,
    source_lang,
    target_lang,
    arr_context,
    series_id,
    *,
    fmt,
    validation_retries=2,
    speech=False,
):
    """Translate a file and assess the exact lines passed to SRT and ASS writers."""
    import translator.core as core
    from translation import get_translation_manager
    from translation.memory_scope import memory_scope
    from translator.manager import _load_glossary_entries

    def validate(answers):
        valid, errors = core.validate_translation_output(lines, answers, format=fmt)
        gaps = set()
        if speech and len(answers) == len(lines):
            # Retry a missing line before judging unrelated short translations
            # by their length. Names and numbers can legitimately be identical.
            gaps = {
                i
                for i, (src, out) in enumerate(zip(lines, answers))
                if src.strip()
                and (not out.strip() or _copied_script(src, out, source_lang, target_lang))
            }
            if gaps:
                return False, [f"Missing or copied speech lines: {len(gaps)}"], gaps
            if all(src.strip() == out.strip() for src, out in zip(lines, answers) if src.strip()):
                return False, ["Untranslated transcript"], set(range(len(lines)))
        return valid, errors, gaps

    pkg = core._pkg()
    options = dict(
        source_lang=source_lang,
        target_lang=target_lang,
        arr_context=arr_context,
        series_id=series_id,
    )
    enabled, threshold, max_retries = pkg._get_quality_config()
    if enabled:
        # Keep the exact same profile and approved terms even if settings change
        # while a long file is being translated.
        _, chain = core._resolve_backend_for_context(arr_context, target_lang)
        glossary = _load_glossary_entries(series_id, target_lang)
        options["resolved_profile"] = (chain, glossary)
    translated, result = pkg._translate_with_manager(lines, **options)
    kept = set(result.kept_lines)
    valid, errors, gaps = validate(translated)
    for attempt in range(validation_retries):
        if valid:
            break
        if abort_requested():
            raise TranslationAbortedError("asked to stop before translation validation retry")
        retry_from = _retry_window(lines, translated, gaps)
        logger.warning(
            "Retrying %d/%d %s lines after failed validation (%d/%d): %s",
            retry_from.count(None),
            len(lines),
            fmt,
            attempt + 1,
            validation_retries,
            errors,
        )
        previous = translated
        translated, result = pkg._translate_with_manager(lines, **options, retry_from=retry_from)
        kept.update(result.kept_lines)
        valid, errors, gaps = validate(translated)
        if translated == previous:
            break

    scores = []
    if enabled and len(translated) == len(lines):
        with memory_scope(get_translation_manager(), chain, glossary, series_id):
            translated, scores = core._evaluate_and_retry_lines(
                lines,
                translated,
                source_lang,
                target_lang,
                chain,
                glossary,
                threshold,
                max_retries,
                kept={i for i in kept if i < len(lines) and translated[i] == lines[i]},
            )
        # The quality loop can replace lines in either direction. A stale
        # verdict can both reject a repair and admit a newly inflated result.
        valid, errors, gaps = validate(translated)

    warnings = core._check_translation_quality(lines, translated)
    warnings.extend(f"Validation: {error}" for error in errors)
    for warning in warnings:
        logger.warning("Quality: %s", warning)
    # A retry may have delivered a line an earlier pass had to keep.
    still_kept = frozenset(i for i in kept if i < len(translated) and translated[i] == lines[i])
    return ReviewedTranslation(
        translated, result.backend_name, valid, warnings, scores, threshold, still_kept
    )
