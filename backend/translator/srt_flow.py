"""SRT translation flow.

Extracted from translator/core.py. Owns the three SRT entry points —
``translate_srt_from_stream`` (embedded SRT in an MKV), ``translate_srt_from_file``
(external .srt already on disk), and the shared ``_translate_srt`` core
that does the heavy lifting (HI removal, translation-with-retries,
quality evaluation, output writing).

Same call-time module-lookup pattern as ``translator/ass_flow.py``:
``import translator.core as _core`` inside each function body so
``patch("translator.core.X")`` still affects the helpers at call time
instead of being snapshotted into this module's namespace at import.
"""

import logging
import os
import re
import tempfile

from subtitle_dialogue import sparse_source_reason
from subtitle_encoding import load_subtitle_file
from translation.dialogue import copied_events
from translator.action_record import records_translation
from translator.errors import NO_TRANSLATABLE_DIALOGUE, SPARSE_SOURCE, TranslationAbortedError

logger = logging.getLogger(__name__)


def translate_srt_from_stream(
    mkv_path, stream_info, target_language=None, arr_context=None, source_language=None
):
    """Translate an embedded SRT subtitle stream to target language .{lang}.srt.

    ``source_language`` overrides the assumed source language (translation
    direction) — pass the stream's actual language so a non-English embedded
    sub is translated from its real language, not from the configured default.
    """
    import translator.core as _core

    output_path = _core.get_output_path_for_lang(mkv_path, "srt", target_language)
    _core.check_disk_space(output_path)

    _extract_subtitle_stream = _core._pkg().extract_subtitle_stream

    tmp_path = None
    with tempfile.NamedTemporaryFile(suffix=".srt", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        _extract_subtitle_stream(mkv_path, stream_info, tmp_path)
        return _core._translate_srt(
            tmp_path,
            output_path,
            source="embedded_srt",
            target_language=target_language,
            arr_context=arr_context,
            source_language=source_language,
            video_path=mkv_path,
        )
    except TranslationAbortedError:
        # Cancellation is not a translation failure. Turning it into a failure
        # result costs the item an attempt plus backoff, instead of reaching
        # the runner's release_for_retry() branch that a stop request means.
        raise
    except Exception as e:
        logger.exception("SRT stream translation failed for %s", mkv_path)
        return _core._fail_result(str(e))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


@records_translation
def translate_srt_from_file(
    mkv_path,
    srt_path,
    source="external_srt",
    target_language=None,
    arr_context=None,
    source_language=None,
):
    """Translate an external SRT file to target language .{lang}.srt.

    ``source_language`` overrides the assumed source language so a non-English
    source sidecar/provider sub is translated from its actual language.
    """
    import translator.core as _core

    output_path = _core.get_output_path_for_lang(mkv_path, "srt", target_language)
    _core.check_disk_space(output_path)

    try:
        return _core._translate_srt(
            srt_path,
            output_path,
            source=source,
            target_language=target_language,
            arr_context=arr_context,
            source_language=source_language,
            video_path=mkv_path,
        )
    except TranslationAbortedError:
        # Cancellation is not a translation failure. Turning it into a failure
        # result costs the item an attempt plus backoff, instead of reaching
        # the runner's release_for_retry() branch that a stop request means.
        raise
    except Exception as e:
        logger.exception("SRT file translation failed for %s", mkv_path)
        return _core._fail_result(str(e))


def _translate_srt(
    srt_path,
    output_path,
    source="srt",
    target_language=None,
    arr_context=None,
    source_language=None,
    video_path=None,
):
    """Internal: translate an SRT file.

    SRT is simpler than ASS: no styles to classify, no override tags.

    ``source_language`` overrides the translation-direction source language
    (defaults to the configured ``settings.source_language``). ``video_path``
    is the video the subtitle belongs to; its length judges whether the source
    is too sparse to be the full dialogue.
    """
    import translator.core as _core

    subs = load_subtitle_file(srt_path)
    logger.info("Loaded SRT with %d events", len(subs.events))

    dialog_indices = []
    dialog_texts = []

    for i, event in enumerate(subs.events):
        if event.is_comment:
            continue
        text = event.text.strip()
        if not text:
            continue
        # SRT may have HTML-like tags (<i>, <b>) — strip for translation
        clean = re.sub(r"<[^>]+>", "", text)
        if not clean.strip():
            continue
        dialog_indices.append(i)
        dialog_texts.append(clean)

    if not dialog_texts:
        return _core._fail_result("No dialog lines found in SRT", reason=NO_TRANSLATABLE_DIALOGUE)
    sparse = sparse_source_reason(subs, video_path, is_ass=False)
    if sparse:
        logger.warning("Not translating %s: source looks like signs only (%s)", srt_path, sparse)
        return _core._fail_result(
            f"Source subtitle looks like signs only, not the full dialogue: {sparse}",
            reason=SPARSE_SOURCE,
        )

    _get_settings = _core._pkg().get_settings
    settings = _get_settings()

    # HI-removal before translation
    if settings.hi_removal_enabled:
        from hi_remover import remove_hi_markers

        dialog_texts = [remove_hi_markers(t) for t in dialog_texts]

    logger.info("SRT lines to translate: %d", len(dialog_texts))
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
    validation_errors = []
    is_valid, validation_errors = _core.validate_translation_output(
        dialog_texts, translated_texts, format="srt"
    )
    if not is_valid:
        logger.warning("SRT translation validation failed: %s", validation_errors)
        # Retry logic: max 2 retries
        for retry in range(2):
            logger.info("Retrying SRT translation (attempt %d/2)...", retry + 1)
            translated_texts, translation_result = _tw_manager(
                dialog_texts,
                source_lang=src_lang,
                target_lang=tgt_lang,
                arr_context=arr_context,
                series_id=series_id,
            )
            is_valid, validation_errors = _core.validate_translation_output(
                dialog_texts, translated_texts, format="srt"
            )
            if is_valid:
                break
            logger.warning("SRT retry %d validation failed: %s", retry + 1, validation_errors)

    if len(translated_texts) != len(dialog_texts):
        return _core._fail_result(
            f"Translation count mismatch: expected {len(dialog_texts)}, got {len(translated_texts)}"
        )

    # Quality check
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

    copied = copied_events(subs, dialog_indices, dialog_texts, translated_texts, src_lang, tgt_lang)
    translated_count = 0
    for idx, trans_text in zip(dialog_indices, translated_texts):
        subs.events[idx].text = trans_text.strip()
        translated_count += 1

    _core.check_disk_space(output_path)
    # Repaired and sanitized in memory before anything is written: the
    # provider-download path sanitizes every file, and translated output gets
    # the same treatment so prompt-injected HTML/script content in the model
    # output cannot reach the renderer. A result that fails the check is not
    # saved at all, and the previous subtitle at output_path stays.
    from translator.translation_output import write_translation

    if source == "whisper" and (not is_valid or (copied and len(copied) == len(dialog_indices))):
        return _core._fail_result("Whisper translation failed validation")
    output_path, output_format = write_translation(subs, output_path, "srt", settings)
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
            "format": output_format,
            "untranslated": len(copied),
            "untranslated_events": copied,
            "source": source,
            "quality_warnings": quality_warnings,
            "backend_name": translation_result.backend_name,
            **_quality_stats,
        },
        "error": None,
    }
