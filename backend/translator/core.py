"""Core translation pipeline: translate_file, translate_ass, translate_srt_*, etc."""

import logging
import os
import sys

# Helpers consumed by the ass_flow/srt_flow sibling modules via
# ``import translator.core as _core``. They MUST stay imported here so that
# (a) ``translator.core.X`` is a valid patch target for tests, and (b) the
# moved flow functions can resolve them through the ``_core.*`` namespace.
from translator._helpers import (  # noqa: F401 — re-exported for patches
    _FALLBACK_SOURCE_LANGUAGES,
    _extract_series_id,
    _fail_result,
    _get_whisper_fallback_min_score,
    _is_whisper_enabled,
    _resolve_backend_for_context,
    _skip_result,
    _submit_whisper_job,
    check_disk_space,
    find_any_source_sub,
    find_external_source_sub,
)
from translator.ass_flow import (  # noqa: F401 — re-exported for patches
    _translate_external_ass,
    translate_ass,
)
from translator.errors import NO_TRANSLATABLE_DIALOGUE, SPARSE_SOURCE
from translator.manager import _translate_with_manager  # noqa: F401 — re-exported
from translator.output_paths import (  # noqa: F401 — re-exported for patches
    detect_existing_target_for_lang,
    get_output_path_for_lang,
)
from translator.providers import (
    _search_providers_for_source_sub,
    _search_providers_for_target_ass,
)
from translator.quality import (  # noqa: F401 — re-exported for patches
    _check_translation_quality,
    _compute_quality_stats,
    _evaluate_and_retry_lines,
    _write_quality_sidecar,
    validate_translation_output,
)
from translator.srt_flow import (  # noqa: F401 — re-exported for patches
    _translate_srt,
    translate_srt_from_file,
    translate_srt_from_stream,
)
from translator.target_resolution import resolve_translation_target

logger = logging.getLogger(__name__)


# A source refused for its content: only signs, or nothing to translate at all.
# The next case gets its turn; if none succeeds, this refusal is the answer, so
# its terminal reason reaches the automation queue instead of a generic miss.
_REFUSED_SOURCE_REASONS = frozenset({SPARSE_SOURCE, NO_TRANSLATABLE_DIALOGUE})


def _is_refused_source(result, case, source) -> bool:
    """True when ``result`` refused its source for its content (see above)."""
    if not (result and result.get("reason") in _REFUSED_SOURCE_REASONS):
        return False
    logger.info("Case %s: %s holds no dialogue to translate, trying the next source", case, source)
    return True


def _usable_sibling_source(path, mkv_path) -> bool:
    """Whether the SRT beside a refused ASS may serve as the source."""
    if not os.path.isfile(path):
        return False
    from services.mt_sidecars import machine_translation_paths

    return os.path.normcase(os.path.normpath(path)) not in machine_translation_paths(mkv_path)


def _pkg():
    """Return the translator package module (for patchable symbol lookup).

    Functions that tests patch via patch("translator.X") must look up those
    symbols at call time, not at import time, so they see the patched version.
    """
    return sys.modules["translator"]


# translate_ass lives in translator/ass_flow.py — re-imported below so
# translator.core.translate_ass stays a valid patch target for tests.


# translate_srt_from_stream, translate_srt_from_file, _translate_srt live
# in translator/srt_flow.py — re-imported below so their canonical
# translator.core.* patch targets stay valid for tests.


# _translate_external_ass lives in translator/ass_flow.py — re-imported
# below the other helpers so ``translator.core._translate_external_ass``
# stays a valid patch target for tests.


def translate_file(
    mkv_path,
    force=False,
    arr_context=None,
    target_language=None,
    target_language_name=None,
    source_language=None,
):
    """Translate subtitles for a single MKV file; see :func:`_translate_file`.

    Records the action-log row for a translation that wrote a file (see
    ``translator.action_record``); the flows it calls stay silent meanwhile.
    """
    from translator.action_record import inside_translate_file, record_translation

    with inside_translate_file():
        result = _translate_file(
            mkv_path,
            force=force,
            arr_context=arr_context,
            target_language=target_language,
            target_language_name=target_language_name,
            source_language=source_language,
        )
    record_translation(mkv_path, result, force=force)
    return result


def _translate_file(
    mkv_path,
    force=False,
    arr_context=None,
    target_language=None,
    target_language_name=None,
    source_language=None,
):
    """Translate subtitles for a single MKV file.

    Four-case priority chain (target language ASS is always the goal):

    CASE A: Target ASS exists → Skip (goal achieved)
    CASE B: Target SRT exists → Upgrade attempt:
        B1: Provider search for target ASS
        B2: Source ASS embedded → translate to .{lang}.ass
        B3: No upgrade possible → keep SRT
    CASE C: No target subtitle:
        C1: Source ASS embedded → .{lang}.ass
        C2: Source SRT (embedded/external) → .{lang}.srt
        C3: Provider search for source subtitle → translate
        C4: Nothing → Fall through to Case D
    CASE D: Whisper transcription (if enabled):
        D1: Submit audio transcription to Whisper queue → returns whisper_pending

    After successful translation: notify integrations if context provided.

    Args:
        target_language: Override target language (e.g. "de"). Defaults to config.
        target_language_name: Override target language name (e.g. "German"). Defaults to config.
    """
    from translator.jobs import _notify_integrations, _record_config_hash_for_result

    # Access via package namespace so tests can patch translator.get_settings etc.
    _get_settings = _pkg().get_settings
    _get_media_streams = _pkg().get_media_streams
    _select_best_subtitle_stream = _pkg().select_best_subtitle_stream

    from config_language_data import language_name, normalize_language_code

    settings = _get_settings()
    if target_language:
        tgt_lang = target_language
        tgt_name = target_language_name or language_name(target_language)
    else:
        # UI-started translations pass no language: the item's profile decides,
        # not the hidden global default (#254).
        resolved = resolve_translation_target(mkv_path, arr_context)
        tgt_lang, tgt_name = resolved.code, resolved.name
        source_language = source_language or resolved.source
    # Preferred source language (translation direction). Falls back to the
    # configured global source; callers (e.g. wanted_search) may pass the
    # profile's source_language. When the actual available source is in a
    # different language, that real language is used instead of this preference.
    pref_source = source_language or settings.source_language
    # Multi-language source configuration (all UI/API-configurable).
    any_source = getattr(settings, "auto_translate_any_source", True)
    provider_multilang = getattr(settings, "auto_translate_provider_multilang", True)
    candidate_langs = list(
        getattr(settings, "auto_translate_source_languages", _FALLBACK_SOURCE_LANGUAGES)
    )
    # Ordered source preference: profile/global source first, then the configured
    # candidates, minus the target, de-duplicated.
    source_pref: list[str] = []
    for _lang in [pref_source, *candidate_langs]:
        if _lang and _lang != tgt_lang and _lang not in source_pref:
            source_pref.append(_lang)

    if not os.path.exists(mkv_path):
        raise FileNotFoundError(f"File not found: {mkv_path}")

    logger.info("Processing: %s (target: %s)", mkv_path, tgt_lang)
    probe_data = _get_media_streams(mkv_path)

    if not force:
        from services.suspect_sidecars import existing_ignoring_suspects

        target_status = detect_existing_target_for_lang(mkv_path, tgt_lang, probe_data)
        # A sidecar quarantined as another episode's subtitle is what this
        # translation is to replace; "already exists" would end the search.
        target_status = existing_ignoring_suspects(mkv_path, tgt_lang, target_status)
    else:
        target_status = None

    result = None

    # === CASE A: Target ASS exists → Done ===
    if target_status == "ass":
        logger.info("Case A: Target ASS already exists, skipping")
        return _skip_result(f"{tgt_name} ASS already exists")

    # === CASE B: Target SRT exists → Upgrade attempt to ASS ===
    if target_status == "srt":
        # An automatic ASS upgrade must never replace a genuine target SRT
        # with a translation written back to that exact same SRT path.
        if getattr(settings, "translation_output_format", "auto") == "srt":
            return _skip_result(f"{tgt_name} SRT already exists")
        logger.info("Case B: Target SRT found, attempting upgrade to ASS")

        # B1: Provider search for target ASS
        target_ass_path = _search_providers_for_target_ass(
            mkv_path, arr_context, target_language=tgt_lang
        )
        if target_ass_path:
            logger.info("Case B1: Provider found target ASS (upgrade from SRT)")
            return _skip_result(
                f"{tgt_name} ASS downloaded via provider (upgraded from SRT)",
                output_path=target_ass_path,
            )

        # B2: Source ASS embedded → translate to .{lang}.ass
        #
        # Same rule as C1 below, which this branch never got: a stream whose
        # (assumed) language IS the target wants extraction, not an LLM
        # round-trip. Without it B2 passed no source language at all, so the
        # flow fell back to the global setting and an English-target item with
        # an untagged English track only found out at the bottom of the stack —
        # after loading the whole file — as "refusing same-language translation
        # (en → en)". Six of those on prod in 40 hours (2026-09-10).
        best_ass = _select_best_subtitle_stream(probe_data, format_filter="ass")
        _b2_lang = normalize_language_code(best_ass.get("language") or "") if best_ass else ""
        _b2_src = _b2_lang or pref_source
        _b2_ok = best_ass is not None and normalize_language_code(
            _b2_src
        ) != normalize_language_code(tgt_lang)
        if best_ass and not _b2_ok:
            logger.info(
                "Case B2: embedded ASS is already the target language (%s), not translating it",
                _b2_src,
            )
        if _b2_ok:
            logger.info("Case B2: Upgrading — translating source ASS (%s) to target ASS", _b2_src)
            result = translate_ass(
                mkv_path,
                best_ass,
                probe_data,
                target_language=tgt_lang,
                target_language_name=tgt_name,
                arr_context=arr_context,
                source_language=_b2_src,
            )
            if result["success"]:
                result["stats"]["upgrade_from_srt"] = True
                _record_config_hash_for_result(result, mkv_path)
                _notify_integrations(arr_context, file_path=mkv_path)
                return result

        # B3: No upgrade possible
        logger.info("Case B3: No ASS upgrade available, keeping target SRT")
        return _skip_result(f"{tgt_name} SRT exists, no ASS upgrade available")

    # === CASE C: No target subtitle → Full pipeline ===

    # C1: Source ASS embedded → .{lang}.ass
    best_stream = _select_best_subtitle_stream(probe_data)
    emb_lang = normalize_language_code(best_stream.get("language") or "") if best_stream else ""
    emb_src = emb_lang or pref_source  # translation direction
    # In strict single-source mode, only use an embedded stream that IS the
    # preferred source (or has no language tag); in any-source mode accept it
    # in whatever language it is. Never accept a stream whose (assumed)
    # language IS the target: "translating" it would push a same-language
    # file through the LLM — extraction is the right operation for that
    # stream, and C2b/C3 below still get their chance at a real source.
    refused = None  # first source refused for its content, the answer if nothing works
    emb_ok = (
        best_stream is not None
        and (any_source or not emb_lang or emb_lang == pref_source)
        and normalize_language_code(emb_src) != normalize_language_code(tgt_lang)
    )
    if best_stream and best_stream["format"] == "ass" and emb_ok:
        logger.info("Case C1: Translating source ASS (%s) to target ASS", emb_src)
        result = translate_ass(
            mkv_path,
            best_stream,
            probe_data,
            target_language=tgt_lang,
            target_language_name=tgt_name,
            arr_context=arr_context,
            source_language=emb_src,
        )
        if _is_refused_source(result, "C1", "embedded ASS track"):
            refused = result
        else:
            if result["success"]:
                _record_config_hash_for_result(result, mkv_path)
                _notify_integrations(arr_context, file_path=mkv_path)
            return result

    # C2: Source SRT embedded → .{lang}.srt
    if best_stream and best_stream["format"] == "srt" and emb_ok:
        logger.info("Case C2: Translating embedded source SRT (%s) to target SRT", emb_src)
        result = translate_srt_from_stream(
            mkv_path,
            best_stream,
            target_language=tgt_lang,
            arr_context=arr_context,
            source_language=emb_src,
        )
        if _is_refused_source(result, "C2", "embedded SRT track"):
            refused = refused or result
        else:
            if result["success"]:
                _record_config_hash_for_result(result, mkv_path)
                _notify_integrations(arr_context, file_path=mkv_path)
            return result

    # C2b: External source sidecar → translate. Prefer the configured order; in
    # strict mode only the preferred source language is accepted.
    ext_src, ext_lang = find_any_source_sub(
        mkv_path,
        target_language=tgt_lang,
        preferred_languages=source_pref,
        allow_other=any_source,
    )
    if ext_src:
        if ext_src.lower().endswith(".ass"):
            logger.info("Case C2b: Translating external source ASS (%s) to target ASS", ext_lang)
            result = _translate_external_ass(
                mkv_path,
                ext_src,
                target_language=tgt_lang,
                target_language_name=tgt_name,
                arr_context=arr_context,
                source_language=ext_lang,
            )
        else:
            logger.info("Case C2b: Translating external source SRT (%s) to target SRT", ext_lang)
            result = translate_srt_from_file(
                mkv_path,
                ext_src,
                target_language=tgt_lang,
                arr_context=arr_context,
                source_language=ext_lang,
            )
        sparse = _is_refused_source(result, "C2b", ext_src)
        if sparse:
            refused = refused or result
        sibling_srt = os.path.splitext(ext_src)[0] + ".srt"
        if (
            sparse
            and ext_src.lower().endswith(".ass")
            and _usable_sibling_source(sibling_srt, mkv_path)
        ):
            # Discovery prefers ASS; the same language's SRT may be the full one.
            logger.info("Case C2b: Translating %s instead", sibling_srt)
            result = translate_srt_from_file(
                mkv_path,
                sibling_srt,
                target_language=tgt_lang,
                arr_context=arr_context,
                source_language=ext_lang,
            )
            sparse = _is_refused_source(result, "C2b", sibling_srt)
        if not sparse:
            if result and result["success"]:
                _record_config_hash_for_result(result, mkv_path)
                _notify_integrations(arr_context, file_path=mkv_path)
            return result

    # C3: Provider search for a source subtitle → translate. When multi-language
    # provider search is enabled, try the full configured preference order;
    # otherwise only the preferred source language.
    src_lang_candidates = source_pref if (any_source and provider_multilang) else [pref_source]
    src_path, src_fmt, src_score, src_lang = _search_providers_for_source_sub(
        mkv_path, arr_context, source_languages=src_lang_candidates
    )

    # C3 Whisper-fallback threshold check:
    _min_score = _get_whisper_fallback_min_score()
    _below_threshold = src_path is not None and _min_score > 0 and src_score < _min_score
    if _below_threshold:
        logger.info(
            "Case C3: Provider source score %d < threshold %d for %s -- skipping, will try Whisper fallback",
            src_score,
            _min_score,
            mkv_path,
        )
        src_path = None  # discard below-threshold result; fall through to Case D

    if src_path:
        if src_fmt == "ass":
            logger.info(
                "Case C3: Translating provider source ASS (%s) to target ASS (score=%d)",
                src_lang,
                src_score,
            )
            result = _translate_external_ass(
                mkv_path,
                src_path,
                target_language=tgt_lang,
                target_language_name=tgt_name,
                arr_context=arr_context,
                source_language=src_lang,
            )
        else:
            logger.info(
                "Case C3: Translating provider source SRT (%s) to target SRT (score=%d)",
                src_lang,
                src_score,
            )
            result = translate_srt_from_file(
                mkv_path,
                src_path,
                source="provider_source_srt",
                target_language=tgt_lang,
                arr_context=arr_context,
                source_language=src_lang,
            )
        if result and result["success"]:
            _record_config_hash_for_result(result, mkv_path)
            _notify_integrations(arr_context, file_path=mkv_path)
        return result

    # C4: Nothing found from providers/embedded
    logger.warning("Case C4: No source subtitle found for %s", mkv_path)

    # === CASE D: Whisper transcription as last resort or score-based fallback ===
    if _is_whisper_enabled():
        if _below_threshold:
            logger.info(
                "Case D: Provider score %d below threshold %d, using Whisper fallback for %s",
                src_score,
                _min_score,
                mkv_path,
            )
        else:
            logger.info(
                "Case D: No subtitle source found, attempting Whisper transcription for %s",
                mkv_path,
            )
        whisper_result = _submit_whisper_job(mkv_path, arr_context)
        if whisper_result:
            return whisper_result
        logger.warning(
            "Case D: Whisper transcription not available or failed to submit for %s", mkv_path
        )

    if refused:
        return refused
    if not force and _only_target_audio(probe_data, tgt_lang, mkv_path, arr_context):
        return _skip_result("Only target-language audio and no subtitle source")
    return _fail_result("No source subtitle found to translate from")


def _only_target_audio(probe, language, path=None, context=None):
    from config import _get_language_tags

    tags = _get_language_tags(language)
    streams = [s for s in (probe or {}).get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        return False
    languages = {str((s.get("tags") or {}).get("language") or "").lower().strip() for s in streams}
    if languages - {"", "und"} - set(tags):
        return False
    if not languages.intersection({"", "und"}):
        return True
    if not path and not context:
        return False
    from config_language_data import normalize_language_code
    from db.profiles import get_series_profile, get_series_profile_assignments
    from db.wanted import get_wanted_items_by_path
    from services.media_ids import series_key_for_item

    def matches(code):
        return isinstance(code, str) and (
            code.lower() in tags
            or normalize_language_code(code) == normalize_language_code(language)
        )

    try:
        item = context or {}
        if series_key_for_item(item) is None and path:
            items = get_wanted_items_by_path(path)
            if items:
                item = {**items[0], **item}
        series = series_key_for_item(item)
        if series is None:
            return False
        original = item.get("original_language") or item.get("originalLanguage")
        if isinstance(original, dict):
            original = original.get("iso6391") or original.get("code")
        if original and original != "und":
            return matches(original)
        instance = item.get("instance_name") or None
        assignments = get_series_profile_assignments(instance)
        if series not in assignments and str(series) not in assignments:
            return False
        return matches(get_series_profile(series, instance).get("source_language"))
    except Exception:
        logger.debug("Missing series language for untagged audio", exc_info=True)
        return False


class Translator:
    """Compatibility shim for routes.wanted.extract auto-translate feature.

    Wraps the module-level translate_file function in an object interface
    so that ``Translator().translate_file(path, target_language=lang)`` works.
    """

    def translate_file(self, mkv_path, target_language=None, **kwargs):
        """Delegate to the module-level translate_file function."""
        return translate_file(mkv_path, target_language=target_language, **kwargs)
