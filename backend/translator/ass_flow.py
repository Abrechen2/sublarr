"""External-ASS translation flow.

Extracted from translator/core.py. ``_translate_external_ass`` handles
the ``CASE C3`` branch: translate a downloaded provider source ASS file
into the target language. The bulk of the heavy lifting (quality checks,
validation retries, glossary lookup) runs via helpers that live on
``translator.core`` so tests can keep patching them at their canonical
``translator.core.X`` path.

Module-namespace trick:
The helpers are looked up via ``import translator.core as _core`` *inside*
``_translate_external_ass`` so that ``patch("translator.core.X")``
affects the helper resolution at call time. If we imported them at
module top, the binding in ``translator.ass_flow`` would snapshot the
original function and ignore the patch.
"""

import logging
import os
import tempfile

from ass_drawing import holds_language
from ass_lexer import (
    LAYOUT,
    ASSNeedsReviewError,
    align_break_spelling,
    drop_stray_backslashes,
    lex,
    validate_translation,
)
from ass_utils import (
    classify_styles,
    contains_drawing,
    extract_tags,
    restore_tags,
    split_around_drawings,
    text_outside_drawing,
)
from subtitle_dialogue import sparse_source_reason
from subtitle_encoding import load_subtitle_file
from translation.dialogue import copied_events
from translator.action_record import records_translation
from translator.errors import (
    ASS_REVIEW_REQUIRED,
    NO_TRANSLATABLE_DIALOGUE,
    SPARSE_SOURCE,
    TranslationAbortedError,
)

logger = logging.getLogger(__name__)


def _collect_translatable_events(subs, dialog_styles):
    """Pick the events worth sending to a translator.

    Shared by the embedded and the external ASS path, which selected events
    with the same twenty lines each.

    Skipped are comments, events outside the dialog styles, empty events — and
    drawing commands. A ``{\\pN}`` span holds vector geometry, and
    :func:`extract_tags` removes the very tag that says so, so without the
    explicit check the coordinates reach the model as if they were a sentence.
    Prod 2026-09-17 translated seven such events in a row, each scoring 1 and
    each retried once; see ``tests/test_drawing_lines_not_translated.py``.

    An event that mixes a drawing with dialogue is cut down to its dialogue
    half, and the drawing is carried around the translation byte for byte.
    Filtering alone was not enough: the coordinates still reached the model as
    part of the text, the restored tags then landed inside the translated
    sentence, and the sanitizer cut it down (sandbox VM, rc.9).

    Args:
        subs: Parsed ``pysubs2.SSAFile``
        dialog_styles: Style names classified as dialog

    Returns:
        tuple: (indices, clean_texts, tag_infos, original_lengths, prefixes,
        suffixes, untranslated). The first six are positionally aligned —
        ``indices[n]`` is the event ``clean_texts[n]`` came from, and the
        rebuilt event is ``prefixes[n] + restore_tags(...) + suffixes[n]``.
        ``untranslated`` describes the events left in the source language, so
        the caller can say so rather than reporting an unqualified success.
    """
    indices = []
    texts = []
    tags = []
    orig_lengths = []
    prefixes = []
    suffixes = []
    untranslated = []
    skipped_drawings = 0

    for i, event in enumerate(subs.events):
        if event.is_comment:
            continue
        if event.style not in dialog_styles:
            continue
        if not event.text.strip():
            continue

        try:
            lex(event.text)
        except ASSNeedsReviewError as error:
            untranslated.append(
                {
                    "index": i,
                    "start_ms": int(event.start),
                    "end_ms": int(event.end),
                    "text": event.text[:120],
                    "reason": str(error),
                }
            )
            continue

        prefix = suffix = ""
        body = event.text
        if contains_drawing(event.text):
            if not holds_language(text_outside_drawing(event.text)):
                skipped_drawings += 1
                continue
            split = split_around_drawings(event.text)
            if split is None:
                # Drawings between two pieces of dialogue: one translated
                # string cannot be mapped back onto two runs, and guessing
                # corrupts both. Leaving the event alone is the honest answer —
                # but only if the answer is given, which is why it is collected
                # rather than counted.
                untranslated.append(
                    {
                        "index": i,
                        "start_ms": int(event.start),
                        "end_ms": int(event.end),
                        "text": text_outside_drawing(event.text).strip()[:120],
                        "reason": "dialogue interleaved with drawings",
                    }
                )
                continue
            prefix, body, suffix = split

        clean_text, tag_info, orig_len = extract_tags(body)
        if not holds_language(clean_text):
            continue

        indices.append(i)
        texts.append(clean_text)
        tags.append(tag_info)
        orig_lengths.append(orig_len)
        prefixes.append(prefix)
        suffixes.append(suffix)

    if skipped_drawings:
        logger.info("Skipped %d drawing-only event(s) — not language", skipped_drawings)
    if untranslated:
        # Warning, not info: the file is about to be reported as translated
        # while it still carries source-language lines, and an INFO line among
        # thousands is not telling anyone.
        logger.warning(
            "%d event(s) need ASS review; first at %.3fs: %r",
            len(untranslated),
            untranslated[0]["start_ms"] / 1000,
            untranslated[0]["text"],
        )
        try:
            import decision_log

            decision_log.partial_translation(len(untranslated), untranslated)
        except Exception:  # noqa: BLE001 — instrumentation never breaks a translation
            logger.debug("could not record the partial translation", exc_info=True)

    return indices, texts, tags, orig_lengths, prefixes, suffixes, untranslated


def _empty_selection_result(untranslated):
    import translator.core as _core

    if untranslated:
        result = _core._fail_result(
            "ASS events need review: " + untranslated[0]["reason"], reason=ASS_REVIEW_REQUIRED
        )
        result["stats"] = {
            "untranslated": len(untranslated),
            "untranslated_events": untranslated,
        }
        return result
    return _core._fail_result("No dialog lines found to translate", reason=NO_TRANSLATABLE_DIALOGUE)


def _sparse_source_result(subs, video_path):
    """A failure result when ``subs`` is too sparse to be the full source, else None."""
    import translator.core as _core

    reason = sparse_source_reason(subs, video_path, is_ass=True)
    if not reason:
        return None
    logger.warning("Not translating %s: source looks like signs only (%s)", video_path, reason)
    return _core._fail_result(
        f"Source subtitle looks like signs only, not the full dialogue: {reason}",
        reason=SPARSE_SOURCE,
    )


def _wrap_dialogue(source: str, translated: str) -> str:
    """Reflow one original break at a word boundary after translation."""
    if len(translated) <= 42 or LAYOUT.search(translated):
        return translated
    breaks = LAYOUT.findall(source)
    if len(breaks) != 1 or breaks[0] == r"\h":
        return translated
    # Prefer a clause boundary if it is close to the middle.
    middle = len(translated) / 2
    spaces = [i for i, char in enumerate(translated) if char == " " and 0 < i < len(translated) - 1]
    if not spaces:
        return translated
    cut = min(spaces, key=lambda i: abs(i - middle) - (4 if translated[i - 1] in ",.!?;:" else 0))
    return translated[:cut] + breaks[0] + translated[cut + 1 :]


def _restore_one(source, translated, tags, length, prefix, suffix, model_source):
    """One event rebuilt from its answer, or ASSNeedsReviewError if unsafe."""
    end = len(source) - len(suffix)
    if holds_language(model_source):
        translated = drop_stray_backslashes(align_break_spelling(model_source, translated))
        validate_translation(model_source, translated)
        # A dangling wrap at the end of a model answer creates an empty row.
        if not model_source.rstrip().endswith((r"\N", r"\n")):
            if translated.endswith((r"\N", r"\n")):
                translated = translated[:-2].rstrip()
                validate_translation(model_source, translated)
        translated = _wrap_dialogue(model_source, translated)
    else:
        # Explicit HI removal can erase a whole caption. Use that known
        # local edit, never an empty or invented answer from the model.
        translated = model_source
    restored = prefix + restore_tags(translated, tags, length) + suffix
    original_tokens, _ = lex(source)
    restored_tokens, _ = lex(restored)
    if [t.raw for t in original_tokens if t.kind == "override"] != [
        t.raw for t in restored_tokens if t.kind == "override"
    ]:
        raise ASSNeedsReviewError("ASS override sequence changed during restoration")
    before = "".join(
        t.raw
        for t in original_tokens
        if t.kind == "content" and not t.drawing and t.end <= len(prefix)
    )
    after = "".join(
        t.raw for t in original_tokens if t.kind == "content" and not t.drawing and t.start >= end
    )
    # Compared with the answer, not the source: the model may reflow, but
    # putting its tags back must not split or swallow a break (\ + N).
    if LAYOUT.findall(before + translated + after) != LAYOUT.findall(
        text_outside_drawing(restored)
    ):
        raise ASSNeedsReviewError("ASS layout changed during tag restoration")
    return restored


def _restore_translations(
    subs, indices, translations, tag_infos, lengths, prefixes, suffixes, model_sources
):
    """Rebuild every event from its answer; an unsafe answer costs one line.

    Returns ``(translated_count, rejected)``. A rejected event keeps its source
    text and is described like the selection's untranslated events, so it
    reaches the same partial-translation report. Failing the whole file for one
    line would, with the retry reusing the same memory entry, fail it forever.
    Only structural faults — a changed answer count, or no usable answer at
    all — reject the file.

    Ordinary inline styles retain the existing proportional placement. Geometry
    is confined to untouched prefixes/suffixes; interleaved geometry requires
    review until the backend supports an explicit fragment mapping.
    """
    if len(translations) != len(indices):
        raise ASSNeedsReviewError("ASS translation count mismatch after quality evaluation")
    rejected = []
    for idx, translated, tags, length, prefix, suffix, model_source in zip(
        indices, translations, tag_infos, lengths, prefixes, suffixes, model_sources, strict=True
    ):
        event = subs.events[idx]
        try:
            restored = _restore_one(
                event.text, translated, tags, length, prefix, suffix, model_source
            )
        except ASSNeedsReviewError as error:
            rejected.append(
                {
                    "index": idx,
                    "start_ms": int(event.start),
                    "end_ms": int(event.end),
                    "text": event.text[:120],
                    "reason": str(error),
                }
            )
            continue
        event.text = restored
    if indices and len(rejected) == len(indices):
        raise ASSNeedsReviewError("no usable model answer: " + rejected[0]["reason"])
    if rejected:
        logger.warning(
            "%d ASS answer(s) rejected and left in the source language; first at %.3fs: %s",
            len(rejected),
            rejected[0]["start_ms"] / 1000,
            rejected[0]["reason"],
        )
    return len(indices) - len(rejected), rejected


def translate_ass(
    mkv_path,
    stream_info,
    probe_data,
    target_language=None,
    target_language_name=None,
    arr_context=None,
    source_language=None,
):
    """Translate an ASS subtitle stream to target language .{lang}.ass."""
    # Call-time import so test patches on translator.core.* take effect.
    import translator.core as _core

    output_path = _core.get_output_path_for_lang(mkv_path, "ass", target_language)
    _core.check_disk_space(output_path)

    # Access via package namespace so tests can patch translator.extract_subtitle_stream
    _extract_subtitle_stream = _core._pkg().extract_subtitle_stream

    suffix = ".ass"
    tmp_path = None
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp_path = tmp.name

    try:
        _extract_subtitle_stream(mkv_path, stream_info, tmp_path)

        subs = load_subtitle_file(tmp_path)
        logger.info("Loaded %d events, %d styles", len(subs.events), len(subs.styles))

        dialog_styles, signs_styles = classify_styles(subs)

        (
            dialog_indices,
            dialog_texts,
            dialog_tags,
            dialog_orig_lengths,
            dialog_prefixes,
            dialog_suffixes,
            dialog_untranslated,
        ) = _collect_translatable_events(subs, dialog_styles)

        logger.info(
            "Dialog lines to translate: %d, Signs/Songs kept: %d",
            len(dialog_texts),
            sum(1 for e in subs.events if not e.is_comment and e.style in signs_styles),
        )

        if not dialog_texts:
            return _empty_selection_result(dialog_untranslated)
        sparse = _sparse_source_result(subs, mkv_path)
        if sparse:
            return sparse

        # HI-removal before translation
        _get_settings = _core._pkg().get_settings
        settings = _get_settings()
        if settings.hi_removal_enabled:
            from hi_remover import remove_hi_from_ass_events

            dialog_texts = remove_hi_from_ass_events(dialog_texts)

        series_id = _core._extract_series_id(arr_context)
        tgt_lang = target_language or settings.target_language
        # Resolved once: every step below must agree on the direction. The
        # retries used to read settings.source_language directly, so a job
        # with an explicit source silently changed language mid-file.
        src_lang = source_language or settings.source_language
        # Access _translate_with_manager via package namespace for test patching
        _tw_manager = _core._pkg()._translate_with_manager
        translated_texts, translation_result = _tw_manager(
            dialog_texts,
            source_lang=src_lang,
            target_lang=tgt_lang,
            arr_context=arr_context,
            series_id=series_id,
        )

        if len(translated_texts) != len(dialog_texts):
            return _core._fail_result(
                f"Translation count mismatch: expected {len(dialog_texts)}, got {len(translated_texts)}"
            )

        # Quality check
        quality_warnings = _core._check_translation_quality(dialog_texts, translated_texts)
        for w in quality_warnings:
            logger.warning("Quality: %s", w)

        # LLM quality evaluation + per-line retry for low-quality lines
        quality_scores = []
        _q_cfg = _core._pkg()._get_quality_config
        _q_enabled, _q_threshold, _q_max_retries = _q_cfg()
        if _q_enabled:
            _, _q_fallback_chain = _core._resolve_backend_for_context(arr_context, tgt_lang)
            translated_texts, quality_scores = _core._evaluate_and_retry_lines(
                dialog_texts,
                translated_texts,
                src_lang,
                tgt_lang,
                _q_fallback_chain,
                None,
                _q_threshold,
                _q_max_retries,
            )

        translated_count, restore_rejected = _restore_translations(
            subs,
            dialog_indices,
            translated_texts,
            dialog_tags,
            dialog_orig_lengths,
            dialog_prefixes,
            dialog_suffixes,
            dialog_texts,
        )
        copied = copied_events(
            subs,
            dialog_indices,
            dialog_texts,
            translated_texts,
            src_lang,
            tgt_lang,
            restore_rejected,
        )
        dialog_untranslated = [*dialog_untranslated, *restore_rejected, *copied]

        lang_tag = tgt_lang.upper()
        info_title = subs.info.get("Title", "")
        if not info_title.startswith(f"[{lang_tag}]"):
            subs.info["Title"] = f"[{lang_tag}] {info_title}"

        _core.check_disk_space(output_path)
        # Repaired and sanitized in memory before anything is written: strips
        # drawing-mode/Lua an injected prompt could have coaxed the model into
        # emitting, and a result that fails the check keeps the old target.
        from translator.translation_output import write_translation

        output_path, output_format = write_translation(subs, output_path, "ass", settings)
        logger.info("Saved translation: %s", output_path)

        _core._write_quality_sidecar(output_path, quality_scores)
        from translator._helpers import process_translated_output

        process_translated_output(output_path)
        from nfo_export import maybe_write_nfo

        maybe_write_nfo(
            output_path,
            {
                "translation_backend": translation_result.backend_name
                if "translation_result" in dir()
                else "",
                "source_language": getattr(settings, "source_language", ""),
                "target_language": tgt_lang or getattr(settings, "target_language", ""),
            },
        )
        _quality_stats = (
            _core._compute_quality_stats(quality_scores, _q_threshold) if quality_scores else {}
        )

        return {
            "success": True,
            "output_path": output_path,
            "stats": {
                "total_events": len(subs.events),
                "translated": translated_count,
                "signs_kept": len(signs_styles),
                "dialog_styles": list(dialog_styles),
                "signs_styles": list(signs_styles),
                "format": output_format,
                "source": "embedded_ass",
                "quality_warnings": quality_warnings,
                "untranslated": len(dialog_untranslated),
                "untranslated_events": dialog_untranslated,
                "backend_name": translation_result.backend_name,
                **_quality_stats,
            },
            "error": None,
        }

    except ASSNeedsReviewError as error:
        logger.warning("ASS output needs review: %s", error)
        return _core._fail_result(str(error), reason=ASS_REVIEW_REQUIRED)
    except TranslationAbortedError:
        # Cancellation is not a translation failure. Turning it into a failure
        # result costs the item an attempt plus backoff, instead of reaching
        # the runner's release_for_retry() branch that a stop request means.
        raise
    except Exception as e:
        logger.exception("ASS translation failed for %s", mkv_path)
        return _core._fail_result(str(e))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


@records_translation
def _translate_external_ass(
    mkv_path,
    ass_path,
    target_language=None,
    target_language_name=None,
    arr_context=None,
    source_language=None,
):
    """Translate a downloaded external ASS file to target language.

    ``source_language`` overrides the translation-direction source language so
    a non-English provider/source ASS is translated from its actual language.
    """
    # Call-time import so test patches on translator.core.* take effect.
    import translator.core as _core

    output_path = _core.get_output_path_for_lang(mkv_path, "ass", target_language)
    _core.check_disk_space(output_path)

    try:
        subs = load_subtitle_file(ass_path)
        logger.info("Loaded external ASS: %d events, %d styles", len(subs.events), len(subs.styles))

        dialog_styles, signs_styles = classify_styles(subs)

        (
            dialog_indices,
            dialog_texts,
            dialog_tags,
            dialog_orig_lengths,
            dialog_prefixes,
            dialog_suffixes,
            dialog_untranslated,
        ) = _collect_translatable_events(subs, dialog_styles)

        if not dialog_texts:
            return _empty_selection_result(dialog_untranslated)
        sparse = _sparse_source_result(subs, mkv_path)
        if sparse:
            return sparse

        # HI-removal before translation
        _get_settings = _core._pkg().get_settings
        settings = _get_settings()
        if settings.hi_removal_enabled:
            from hi_remover import remove_hi_from_ass_events

            dialog_texts = remove_hi_from_ass_events(dialog_texts)

        # Extract series_id for glossary
        series_id = _core._extract_series_id(arr_context)
        tgt_lang = target_language or settings.target_language
        # Resolved once: every step below must agree on the direction. The
        # retries used to read settings.source_language directly, so a job
        # with an explicit source silently changed language mid-file.
        src_lang = source_language or settings.source_language
        _tw_manager = _core._pkg()._translate_with_manager
        translated_texts, translation_result = _tw_manager(
            dialog_texts,
            source_lang=src_lang,
            target_lang=tgt_lang,
            arr_context=arr_context,
            series_id=series_id,
        )

        # Validate translation output
        is_valid, validation_errors = _core.validate_translation_output(
            dialog_texts, translated_texts, format="ass"
        )
        if not is_valid:
            logger.warning("Translation validation failed: %s", validation_errors)
            # Retry logic: max 2 retries
            for retry in range(2):
                logger.info("Retrying translation (attempt %d/2)...", retry + 1)
                translated_texts, translation_result = _tw_manager(
                    dialog_texts,
                    source_lang=src_lang,
                    target_lang=tgt_lang,
                    arr_context=arr_context,
                    series_id=series_id,
                )
                is_valid, validation_errors = _core.validate_translation_output(
                    dialog_texts, translated_texts, format="ass"
                )
                if is_valid:
                    break
                logger.warning("Retry %d validation failed: %s", retry + 1, validation_errors)

            if not is_valid:
                logger.error("Translation validation failed after retries: %s", validation_errors)
                # Log for manual review but continue (non-fatal)

        if len(translated_texts) != len(dialog_texts):
            return _core._fail_result(
                f"Translation count mismatch: expected {len(dialog_texts)}, got {len(translated_texts)}"
            )

        quality_warnings = _core._check_translation_quality(dialog_texts, translated_texts)
        if validation_errors:
            quality_warnings.extend([f"Validation: {e}" for e in validation_errors])
        for w in quality_warnings:
            logger.warning("Quality: %s", w)

        # LLM quality evaluation + per-line retry for low-quality lines
        quality_scores = []
        _q_cfg = _core._pkg()._get_quality_config
        _q_enabled, _q_threshold, _q_max_retries = _q_cfg()
        if _q_enabled:
            _, _q_fallback_chain = _core._resolve_backend_for_context(arr_context, tgt_lang)
            translated_texts, quality_scores = _core._evaluate_and_retry_lines(
                dialog_texts,
                translated_texts,
                src_lang,
                tgt_lang,
                _q_fallback_chain,
                None,
                _q_threshold,
                _q_max_retries,
            )

        translated_count, restore_rejected = _restore_translations(
            subs,
            dialog_indices,
            translated_texts,
            dialog_tags,
            dialog_orig_lengths,
            dialog_prefixes,
            dialog_suffixes,
            dialog_texts,
        )
        copied = copied_events(
            subs,
            dialog_indices,
            dialog_texts,
            translated_texts,
            src_lang,
            tgt_lang,
            restore_rejected,
        )
        dialog_untranslated = [*dialog_untranslated, *restore_rejected, *copied]

        lang_tag = tgt_lang.upper()
        info_title = subs.info.get("Title", "")
        if not info_title.startswith(f"[{lang_tag}]"):
            subs.info["Title"] = f"[{lang_tag}] {info_title}"

        _core.check_disk_space(output_path)
        # Repaired and sanitized in memory before anything is written (see above).
        from translator.translation_output import write_translation

        output_path, output_format = write_translation(subs, output_path, "ass", settings)
        logger.info("Saved translation from external source: %s", output_path)

        _core._write_quality_sidecar(output_path, quality_scores)
        from translator._helpers import process_translated_output

        process_translated_output(output_path)
        from nfo_export import maybe_write_nfo

        maybe_write_nfo(
            output_path,
            {
                "translation_backend": translation_result.backend_name
                if "translation_result" in dir()
                else "",
                "source_language": src_lang,
                "target_language": target_language or settings.target_language,
            },
        )
        _quality_stats = (
            _core._compute_quality_stats(quality_scores, _q_threshold) if quality_scores else {}
        )

        return {
            "success": True,
            "output_path": output_path,
            "stats": {
                "total_events": len(subs.events),
                "translated": translated_count,
                "signs_kept": len(signs_styles),
                "dialog_styles": list(dialog_styles),
                "signs_styles": list(signs_styles),
                "format": output_format,
                "source": "provider_source_ass",
                "quality_warnings": quality_warnings,
                "untranslated": len(dialog_untranslated),
                "untranslated_events": dialog_untranslated,
                "backend_name": translation_result.backend_name,
                **_quality_stats,
            },
            "error": None,
        }

    except ASSNeedsReviewError as error:
        logger.warning("ASS output needs review: %s", error)
        return _core._fail_result(str(error), reason=ASS_REVIEW_REQUIRED)
    except TranslationAbortedError:
        # Cancellation is not a translation failure. Turning it into a failure
        # result costs the item an attempt plus backoff, instead of reaching
        # the runner's release_for_retry() branch that a stop request means.
        raise
    except Exception as e:
        logger.exception("External ASS translation failed for %s", mkv_path)
        return _core._fail_result(str(e))
