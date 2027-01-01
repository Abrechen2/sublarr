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

from services.sidecar_lookup import is_partial_kind
from subtitle_dialogue import sparse_source_reason
from subtitle_encoding import load_subtitle_file
from translation.dialogue import copied_events
from translator.action_record import records_translation
from translator.errors import NO_TRANSLATABLE_DIALOGUE, SPARSE_SOURCE, TranslationAbortedError
from translator.quality import translate_and_review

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
    *,
    speech_limits=(),
    modifiers=(),
):
    """Translate an external SRT file to target language .{lang}.srt.

    ``source_language`` overrides the assumed source language so a non-English
    source sidecar/provider sub is translated from its actual language.
    ``modifiers`` name the kind of the source (forced, hi, sdh), kept in the output name.
    """
    import translator.core as _core

    output_path = _core.get_output_path_for_lang(
        mkv_path, "srt", target_language, **({"modifiers": modifiers} if modifiers else {})
    )
    _core.check_disk_space(output_path)

    try:
        return _core._translate_srt(
            srt_path,
            output_path,
            source=source,
            target_language=target_language,
            arr_context=arr_context,
            source_language=source_language,
            # A forced track has few lines on purpose: not measured against the video.
            video_path=None if is_partial_kind(modifiers) else mkv_path,
            **({"speech_limits": speech_limits} if speech_limits else {}),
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
    *,
    speech_limits=(),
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
    review = translate_and_review(
        dialog_texts,
        src_lang,
        tgt_lang,
        arr_context,
        series_id,
        fmt="srt",
        speech=source == "whisper",
    )
    if len(review.lines) != len(dialog_texts):
        return _core._fail_result(
            f"Translation count mismatch: expected {len(dialog_texts)}, got {len(review.lines)}"
        )

    translated_count = 0
    for idx, trans_text in zip(dialog_indices, review.lines):
        subs.events[idx].text = trans_text.strip()
        translated_count += 1

    if source == "whisper" and speech_limits:
        from whisper.cues import add_reading_time

        add_reading_time(subs.events, speech_limits)
    copied = copied_events(
        subs, dialog_indices, dialog_texts, review.lines, src_lang, tgt_lang, kept=review.kept
    )
    if source == "whisper" and (not review.valid or len(copied) == len(dialog_indices)):
        return _core._fail_result("Whisper translation failed validation")

    _core.check_disk_space(output_path)
    # Repaired and sanitized in memory before anything is written: the
    # provider-download path sanitizes every file, and translated output gets
    # the same treatment so prompt-injected HTML/script content in the model
    # output cannot reach the renderer. A result that fails the check is not
    # saved at all, and the previous subtitle at output_path stays.
    from translator.translation_output import write_translation

    output_path, output_format = write_translation(subs, output_path, "srt", settings)
    logger.info("Saved translation: %s", output_path)

    _core._write_quality_sidecar(output_path, review.scores)
    from translator._helpers import process_translated_output

    process_translated_output(output_path)
    from nfo_export import maybe_write_nfo

    maybe_write_nfo(
        output_path,
        {
            "translation_backend": review.backend_name,
            "source_language": src_lang,
            "target_language": target_language or settings.target_language,
        },
    )
    _quality_stats = (
        _core._compute_quality_stats(review.scores, review.threshold) if review.scores else {}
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
            "quality_warnings": review.warnings,
            "backend_name": review.backend_name,
            **_quality_stats,
        },
        "error": None,
    }
