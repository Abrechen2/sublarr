"""Translation manager orchestration: glossary, cache, batching, fallback."""

import logging
import sys

from services.scheduler.cancellation import abort_requested
from translation import get_translation_manager
from translation.context_windower import build_chunks
from translation.dialogue import needs_retry, plain_dialogue
from translator._helpers import (
    _get_cache_config,
    _resolve_backend_for_context,
)
from translator.cache import _apply_translation_cache, _store_translations_in_cache
from translator.errors import TranslationAbortedError
from translator.output_guard import find_chat_filler, find_script_mismatch, find_untranslated_echo

logger = logging.getLogger(__name__)


def _pkg():
    """Return the translator package module (for patchable symbol lookup)."""
    return sys.modules["translator"]


#: Source-language lines a translation may hold, or a tenth of the file if that is more.
_MAX_KEPT_LINES = 3


def _translate_with_manager(
    lines,
    source_lang,
    target_lang,
    arr_context=None,
    series_id=None,
    *,
    retry_from=None,
    resolved_profile=None,
):
    """Translate lines using TranslationManager with profile-based backend selection.

    Resolves the backend and fallback chain from the language profile associated
    with the arr_context, loads glossary entries if a series_id is provided,
    and delegates to TranslationManager.translate_with_fallback().

    Args:
        lines: List of subtitle text lines to translate
        source_lang: ISO 639-1 source language code
        target_lang: ISO 639-1 target language code
        arr_context: Optional dict with sonarr_series_id or radarr_movie_id
        series_id: Optional Sonarr series ID for glossary lookup
        retry_from: Prior answers to keep, with None marking lines requiring a fresh answer.
        resolved_profile: Backend chain and approved glossary shared with quality evaluation.

    Returns:
        tuple[list[str], TranslationResult]: Translated lines and result metadata

    Raises:
        RuntimeError: If all backends in the fallback chain fail
        ValueError: If source and target language are the same — a
            same-language "translation" is an LLM round-trip that degrades
            the subtitle and poisons the translation memory (prod
            2026-08-30). Callers must not request it; raising loudly here
            makes any future caller bug visible instead of destructive.
    """
    from config_language_data import normalize_language_code

    def _primary_subtag(raw: str) -> str:
        """Reduce a tag to the language itself, dropping any region or script.

        normalize_language_code is a table lookup and hands an unknown tag back
        unchanged, so ``en-US`` never equalled ``en`` and slipped past this
        guard (found 2026-09-03 by probing the deployed 1.14.0-rc.4). The
        table knows ``pt-br`` and a handful like it; everything else has to be
        cut here. The trade-off is deliberate: a script conversion such as
        zh-Hans → zh-Hant is refused too, because that is not what this
        pipeline does — it would be an LLM round-trip on an identical
        language, which is exactly what this guard exists to stop.
        """
        return normalize_language_code(raw or "").replace("_", "-").split("-")[0]

    _src_norm = _primary_subtag(source_lang)
    _tgt_norm = _primary_subtag(target_lang)
    if _src_norm and _src_norm == _tgt_norm:
        raise ValueError(f"refusing same-language translation ({source_lang} → {target_lang})")

    if resolved_profile is None:
        _, fallback_chain = _resolve_backend_for_context(arr_context, target_lang)
        glossary_entries = _load_glossary_entries(series_id, target_lang)
    else:
        fallback_chain, glossary_entries = resolved_profile

    from translation.memory_scope import memory_scope

    manager = get_translation_manager()
    with memory_scope(manager, fallback_chain, glossary_entries, series_id):
        return _translate_scoped(
            manager,
            lines,
            source_lang,
            target_lang,
            fallback_chain,
            glossary_entries,
            retry_from=retry_from,
        )


def _translate_scoped(
    manager, lines, source_lang, target_lang, fallback_chain, glossary_entries, *, retry_from=None
):
    # --- Translation memory cache lookup ---
    cache_enabled, similarity_threshold = _get_cache_config()

    if retry_from is not None:
        # A rejected answer may already be in memory. Treat the affected
        # positions as misses, preserving the original context and good lines.
        if len(retry_from) != len(lines):
            raise ValueError("Invalid translation retry window")
        cached_results = retry_from
        uncached_indices = [i for i, text in enumerate(retry_from) if text is None]
        uncached_lines = [lines[i] for i in uncached_indices]
    elif cache_enabled and lines:
        cached_results, uncached_indices, uncached_lines = _apply_translation_cache(
            lines, source_lang, target_lang, similarity_threshold
        )
        cache_hits = sum(1 for r in cached_results if r is not None)
        if cache_hits:
            logger.debug(
                "Translation memory: %d/%d lines from cache, %d need LLM",
                cache_hits,
                len(lines),
                len(uncached_lines),
            )
    else:
        cached_results = [None] * len(lines)
        uncached_indices = list(range(len(lines)))
        uncached_lines = list(lines)

    # If every line was served from cache, skip LLM entirely
    if not uncached_lines:
        from translation.base import TranslationResult

        synthetic = TranslationResult(
            success=True,
            translated_lines=cached_results,
            backend_name="translation_memory",
            error=None,
        )
        return cached_results, synthetic

    # Translate only the uncached lines via LLM, in batch_size chunks
    _get_settings = _pkg().get_settings
    batch_size = getattr(_get_settings(), "batch_size", 15) or 15

    # For a few scattered validation failures do not tell a local model that
    # unrelated lines are one scene. Bound extra calls and keep paid batching.
    if (
        retry_from is not None
        and fallback_chain == ["ollama"]
        and 1 < len(uncached_indices) <= 3
        and uncached_indices[-1] - uncached_indices[0] + 1 > len(uncached_indices)
        and getattr(_get_settings(), "translation_context_enabled", True)
    ):
        batch_size = 1

    all_translated, result = _translate_in_batches(
        manager,
        uncached_lines,
        source_lang,
        target_lang,
        fallback_chain,
        glossary_entries,
        batch_size,
        cache_enabled=cache_enabled,
        source_window=(lines, uncached_indices) if len(lines) != len(uncached_lines) else None,
    )

    # Merge cached + freshly translated lines in original order
    output = list(cached_results)
    for out_idx, translated in zip(uncached_indices, all_translated):
        output[out_idx] = translated

    result.kept_lines = [uncached_indices[i] for i in result.kept_lines]
    # A file of source text is not a translation. A few lines are a partial one.
    kept_count = len(result.kept_lines)
    if kept_count and (
        kept_count == len(lines) or kept_count > max(_MAX_KEPT_LINES, len(lines) // 10)
    ):
        raise RuntimeError(
            f"Translation failed: {kept_count} of {len(lines)} lines would be "
            "kept in the source language"
        )

    # No bulk write here any more. `_translate_in_batches` stores each batch
    # the moment it is verified, so a run that dies partway keeps what it
    # finished. Writing again here would store every line a second time.

    return output, result


def _load_glossary_entries(series_id, target_lang=None):
    """Load glossary entries (global + per-series) if glossary is enabled.

    Pending suggestions (``approved == 0``) are left out here, not later:
    DeepL and Google build native glossaries from these entries without
    looking at the flag, and before 2026-11 both paths here dropped it, so a
    pending suggestion was applied as if it had been accepted.

    Args:
        series_id: Optional Sonarr series ID for per-series glossary
        target_lang: Target language; entries written for another language
            are left out, entries without a language always apply

    Returns:
        list[dict] | None: Glossary entries or None if disabled/unavailable
    """
    _get_settings = _pkg().get_settings
    if not getattr(_get_settings(), "glossary_enabled", True):
        return None

    try:
        if series_id:
            from db.translation import get_merged_glossary_for_series

            entries = get_merged_glossary_for_series(series_id, target_lang)
        else:
            from db.translation import get_global_glossary

            entries = [
                {
                    "source_term": e["source_term"],
                    "target_term": e["target_term"],
                    "approved": e.get("approved", 1),
                }
                for e in get_global_glossary(target_lang)
            ]
        entries = [e for e in entries if e.get("approved", 1) != 0]
        if entries:
            max_terms = getattr(_get_settings(), "glossary_max_terms", 100)
            entries = entries[:max_terms]
            logger.debug("Loaded %d glossary entries (series %s)", len(entries), series_id)
            return entries
    except Exception as e:
        # Not fatal, but a translation without its glossary drifts on terms.
        logger.warning("Failed to load glossary: %s", e)

    return None


def _cache_batch(cache_enabled, source_lines, result, source_lang, target_lang):
    """Write one verified batch to the translation memory.

    The backend name comes off this batch's own result rather than the file's
    last one: with a fallback chain, batches in a single file can legitimately
    come from different backends, and the memory records which produced what.
    """
    if not cache_enabled:
        return
    _store_translations_in_cache(
        list(source_lines),
        list(result.translated_lines),
        source_lang,
        target_lang,
        backend=getattr(result, "backend_name", None),
    )


def _verify_batch(result, expected_count, batch_label, target_lang=None, source_lines=None):
    """Verify one backend result before it may reach the file or the cache.

    Checks line count, rejects chat filler, and — when the target language
    is known — rejects output in the wrong writing system. The count check
    alone cannot catch a conversational reply in a single-line batch (that
    reply is exactly one line — how 1124 chat replies reached the prod
    translation memory during the batch_size=1 era), and neither check
    catches the model echoing its input: a Chinese source sent through an
    "English → German" prompt comes back Chinese, one line per line. Between
    two Latin languages the script check is blind too, so with
    ``source_lines`` a batch that came back mostly unchanged is rejected.

    Raises:
        RuntimeError: If the count is off, a line is filler, the script is
            wrong or the batch came back untranslated, so the batch fails like any other translation failure and
            nothing is cached.
    """
    if len(result.translated_lines) != expected_count:
        raise RuntimeError(
            f"{batch_label} returned {len(result.translated_lines)} lines, "
            f"expected {expected_count}. Aborting to prevent cache pollution."
        )
    suspects = find_chat_filler(result.translated_lines)
    if suspects:
        idx, text = suspects[0]
        raise RuntimeError(
            f"{batch_label} returned chat filler instead of a translation "
            f"(line {idx + 1}: {text[:80]!r}). Aborting to prevent cache pollution."
        )
    if target_lang:
        wrong_script = find_script_mismatch(result.translated_lines, target_lang)
        if wrong_script:
            raise RuntimeError(
                f"{batch_label} came back in the wrong script ({wrong_script}). "
                "Aborting to prevent cache pollution."
            )
    if source_lines is not None:
        echo = find_untranslated_echo(source_lines, result.translated_lines)
        if echo:
            raise RuntimeError(
                f"{batch_label} came back untranslated ({echo}). "
                "Aborting to prevent cache pollution."
            )


def _retry_dialogue(
    manager, lines, result, source_lang, target_lang, glossary_entries, lookback, lookahead
):
    """Retry isolated bad lines locally once, without starting a paid fallback."""
    if result.backend_name != "ollama" or source_lang != "en" or target_lang != "de":
        return
    suspects = [
        i
        for i, (src, out) in enumerate(zip(lines, result.translated_lines))
        if needs_retry(src, out, source_lang, target_lang)
    ]
    if not suspects:
        return
    context = getattr(_pkg().get_settings(), "translation_context_enabled", True)
    for i in suspects[:3]:
        if abort_requested():
            raise TranslationAbortedError("asked to stop during line retry")
        src = plain_dialogue(lines[i])
        before = ((lookback or []) + lines[:i])[-3:] if context else []
        after = (lines[i + 1 :] + (lookahead or []))[:2] if context else []
        try:
            retry = manager.translate_with_fallback(
                [src],
                source_lang,
                target_lang,
                ["ollama"],
                glossary_entries,
                lookback=before or None,
                lookahead=after or None,
            )
            if not retry.success:
                continue
            _verify_batch(retry, 1, "dialogue retry", target_lang=target_lang, source_lines=[src])
            candidate = retry.translated_lines[0]
            if not candidate or needs_retry(src, candidate, source_lang, target_lang):
                continue
            from ass_lexer import validate_translation

            validate_translation(src, candidate)
        except TranslationAbortedError:
            raise
        except Exception as exc:
            logger.warning("Translation retry failed on line %d: %s", i + 1, type(exc).__name__)
            continue
        result.translated_lines[i] = candidate


def _translate_batch_or_split(
    manager,
    batch_lines,
    source_lang,
    target_lang,
    fallback_chain,
    glossary_entries,
    cache_enabled,
    label,
    *,
    lookback=None,
    lookahead=None,
):
    """Translate one batch; on failure translate its halves instead.

    A batch the backend cannot deliver used to end the file. The failures are
    deterministic, so the next run dies at the same place and the episode never
    completes: production logged 882 line-count failures between 2026-07-10 and
    2026-08-24, the same error texts recurring on nine of the last ten days.

    Splitting is not a repair, it removes the opportunity: two source events
    carrying one sentence can only be merged into one output line while they
    sit in the same request. It also costs context, so it happens only after
    the backend's own strict retry has already failed.

    A single line whose answer stays unusable keeps its source text and is
    listed in ``kept_lines``, so one caption does not cost the episode (#146);
    the caller reports it and limits how many a file may hold. A line that
    fails because no backend could answer still raises. ``_verify_batch`` screens every
    result on the way back however small the batch got: the batch_size=1 era
    put 1124 chat-filler lines into the production translation memory.

    Returns:
        tuple[list[str], TranslationResult]: translated lines and the result
            of the last successful (sub-)batch.
    """
    result = manager.translate_with_fallback(
        batch_lines,
        source_lang,
        target_lang,
        fallback_chain,
        glossary_entries,
        lookback=lookback,
        lookahead=lookahead,
    )
    failure = None
    content_failure = True
    if not result.success:
        failure = result.error
        content_failure = result.content_rejected
    else:
        try:
            _verify_batch(
                result,
                len(batch_lines),
                f"Batch {label}",
                target_lang=target_lang,
                source_lines=batch_lines,
            )
        except RuntimeError as exc:
            failure = str(exc)

    if failure is None:
        _retry_dialogue(
            manager,
            batch_lines,
            result,
            source_lang,
            target_lang,
            glossary_entries,
            lookback,
            lookahead,
        )
        # Cached here, not after the loop: everything up to this point is
        # verified and paid for, and a later failure must not take it.
        _cache_batch(cache_enabled, batch_lines, result, source_lang, target_lang)
        return list(result.translated_lines), result

    if len(batch_lines) <= 1:
        if not content_failure:
            raise RuntimeError(f"Translation failed on batch {label}: {failure}")
        logger.warning("Batch %s: keeping the source line (%s)", label, failure)
        result.translated_lines = list(batch_lines)
        result.kept_lines = [0]
        return list(batch_lines), result

    middle = len(batch_lines) // 2
    first, second = batch_lines[:middle], batch_lines[middle:]
    logger.warning(
        "Batch %s failed (%s) — retrying as %d + %d lines",
        label,
        failure,
        len(first),
        len(second),
    )

    # A split subdivides one chunk into a whole tree of requests, and the
    # loop's own stop check only runs between chunks. Without this one, a
    # batch halving its way down runs on past a stop request for the length of
    # that tree — the delay behind 43 of the 61 abandoned runs in the 30 days
    # to 2026-08-22. Whatever the halves already finished is cached.
    if abort_requested():
        raise TranslationAbortedError(
            f"asked to stop while splitting batch {label}; "
            "the finished batches are cached and the next attempt resumes from them"
        )

    # Each half gets the other as context, so splitting costs as little
    # coherence as it can. LLM backends that ignore context are unaffected.
    context_enabled = getattr(_pkg().get_settings(), "translation_context_enabled", True)
    first_lines, first_result = _translate_batch_or_split(
        manager,
        first,
        source_lang,
        target_lang,
        fallback_chain,
        glossary_entries,
        cache_enabled,
        f"{label}a",
        lookback=lookback,
        lookahead=second if context_enabled else None,
    )
    second_lines, second_result = _translate_batch_or_split(
        manager,
        second,
        source_lang,
        target_lang,
        fallback_chain,
        glossary_entries,
        cache_enabled,
        f"{label}b",
        lookback=first if context_enabled else None,
        lookahead=lookahead,
    )
    second_result.kept_lines = first_result.kept_lines + [
        len(first_lines) + i for i in second_result.kept_lines
    ]
    return first_lines + second_lines, second_result


def _translate_in_batches(
    manager,
    lines,
    source_lang,
    target_lang,
    fallback_chain,
    glossary_entries,
    batch_size,
    cache_enabled=True,
    source_window=None,
):
    """Translate lines via LLM, chunking into batches if needed.

    Each batch is written to the translation memory as soon as it comes back
    verified, rather than the whole file being written once at the end. A run
    that stops partway — a line-count mismatch, a container restart, a
    scheduler timeout — then keeps the batches it finished, and the next
    attempt pays only for the remainder. The memory is the resume mechanism;
    there is no progress column and no partial file on disk.

    Prod 2026-08-16: 176 failed translation jobs against 160 successful in 24
    hours, failures observed as deep as batch 150, every one of them
    discarding everything before it.

    Args:
        manager: TranslationManager instance
        lines: Lines to translate (uncached subset)
        source_lang: Source language code
        target_lang: Target language code
        fallback_chain: List of backend names to try in order
        glossary_entries: Optional glossary entries for translation
        batch_size: Maximum lines per LLM call
        source_window: Original dialogue and positions of cache misses, for context.
        cache_enabled: Whether to write finished batches to the translation
            memory. The caller has already resolved this; passing it avoids a
            second config read per file.

    Returns:
        tuple[list[str], TranslationResult]: All translated lines and last result
    """
    from services.live_activity import update as activity_update

    activity_update(source=source_lang, target=target_lang, done=0, total=len(lines))
    if len(lines) <= batch_size and source_window is None:
        # Single batch path: no surrounding lines to provide as context.
        return _translate_batch_or_split(
            manager,
            lines,
            source_lang,
            target_lang,
            fallback_chain,
            glossary_entries,
            cache_enabled,
            "1",
        )

    # Multi-batch path: pre-chunk the file with lookback/lookahead context so
    # LLM backends can resolve pronouns and keep terminology consistent across
    # batch boundaries. See translation.context_windower.build_chunks.
    _get_settings = _pkg().get_settings
    settings = _get_settings()
    if getattr(settings, "translation_context_enabled", True):
        lookback_n = getattr(settings, "translation_context_lookback_lines", 10)
        lookahead_n = getattr(settings, "translation_context_lookahead_lines", 5)
    else:
        lookback_n = 0
        lookahead_n = 0

    chunks = build_chunks(
        lines,
        batch_size=batch_size,
        lookback=lookback_n,
        lookahead=lookahead_n,
    )

    logger.debug(
        "Translating %d lines in %d chunks (batch_size=%d, lookback=%d, lookahead=%d)",
        len(lines),
        len(chunks),
        batch_size,
        lookback_n,
        lookahead_n,
    )

    all_translated: list[str] = []
    kept: list[int] = []
    last_result = None

    for i, chunk in enumerate(chunks):
        # The batch boundary is this job's only honest stopping point. The
        # drain worker checks between queue items, but one item is a whole
        # translation — prod measured those at ~16 minutes against a 900s
        # grace, which is why 43 of 61 abandoned runs in the 30 days to
        # 2026-08-22 were subtitle_automation. Everything above this line is
        # already cached, so stopping here costs the remainder, not the file.
        if abort_requested():
            raise TranslationAbortedError(
                f"asked to stop after {i} of {len(chunks)} batches; "
                "the finished batches are cached and the next attempt resumes from them"
            )
        before, after = chunk.lookback, chunk.lookahead
        if source_window is not None:
            # Cache hits still belong to the scene and may resolve a pronoun.
            original, positions = source_window
            first = positions[chunk.batch_start_index]
            end = positions[chunk.batch_start_index + len(chunk.batch) - 1] + 1
            before = original[max(0, first - lookback_n) : first]
            after = original[end : end + lookahead_n]
        chunk_lines, chunk_result = _translate_batch_or_split(
            manager,
            chunk.batch,
            source_lang,
            target_lang,
            fallback_chain,
            glossary_entries,
            cache_enabled,
            str(i + 1),
            # Empty list -> None so LLM prompt assembly skips context sections
            # entirely for the first (no lookback) and last (no lookahead) chunks.
            lookback=before or None,
            lookahead=after or None,
        )
        kept.extend(len(all_translated) + i for i in chunk_result.kept_lines)
        all_translated.extend(chunk_lines)
        activity_update(done=len(all_translated))
        last_result = chunk_result

    last_result.kept_lines = kept
    return all_translated, last_result
