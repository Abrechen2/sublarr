"""Translator helper utilities — small functions with no intra-package dependencies."""

import io
import logging
import os
import shutil
from pathlib import Path

from config import get_settings

# Plan B6 — post-processing pipeline trigger (module-level import so tests can
# patch("translator._helpers.run_trigger")).
from post_processing.pipeline import run_trigger

logger = logging.getLogger(__name__)

MIN_FREE_SPACE_MB = 100


class TranslatedOutputRejectedError(RuntimeError):
    """The sanitizer could not read a translation result; nothing was written."""


def _event_starts(path: str) -> list[int] | None:
    try:
        from subtitle_encoding import load_subtitle_file

        return [e.start for e in load_subtitle_file(path).events]
    except Exception:  # noqa: BLE001 — unreadable: nothing to realign
        return None


def _realign_quality_scores(output_path: str, before: list[int], after: list[int]) -> None:
    """Drop the scores of the cues processing removed, so the rest stay on their cue.

    Removing a cue does not move the others, so the kept cues are found by
    their start times in order. If processing also moved cues the scores
    cannot be matched and the sidecar is removed rather than left wrong.
    """
    import json

    sidecar = output_path + ".quality.json"
    try:
        with open(sidecar, encoding="utf-8") as fh:
            scores = json.load(fh)
    except (OSError, ValueError):
        return
    if not isinstance(scores, list) or len(scores) != len(before):
        return
    kept, i = [], 0
    for start in after:
        while i < len(before) and before[i] != start:
            i += 1
        if i == len(before):
            kept = None
            break
        kept.append(scores[i])
        i += 1
    try:
        if kept is None:
            os.remove(sidecar)
        else:
            with open(sidecar, "w", encoding="utf-8") as fh:
                json.dump(kept, fh)
    except OSError as exc:
        logger.warning("quality sidecar %s not realigned: %s", sidecar, exc)


def process_translated_output(output_path: str) -> None:
    """Give a translation the same processing as a download (HI removal, fixes).

    Only provider downloads ran the pipeline: on prod 2026-10-30 a German
    translation of an English CC track kept 141 "[HERMES stöhnt]" markers
    although HI removal was switched on. Call after the quality sidecar is
    written; cues the processing removes take their scores with them. Never
    raises — the translation is saved either way.
    """
    try:
        from services.processing_pipeline import process_new_sidecar

        before = _event_starts(output_path)
        process_new_sidecar(output_path)
        after = _event_starts(output_path)
        if before is not None and after is not None and len(after) != len(before):
            _realign_quality_scores(output_path, before, after)
    except Exception as exc:  # noqa: BLE001 — processing is best-effort
        logger.warning("[pipeline] translation post-processing failed for %s: %s", output_path, exc)


def save_translated_output(subs, output_path: str, fmt: str) -> None:
    """Serialise, repair and sanitize a translation in memory, then write it once.

    The flows used to write the result, then repair the file, then sanitize it
    in place — so a result the sanitizer could not read stayed on disk, and
    whatever subtitle was at ``output_path`` before was already overwritten.
    Now nothing touches the target until the bytes have passed the sanitizer
    (owner decision 2026-09-30). Repair stays best-effort, as before.

    Raises:
        TranslatedOutputRejectedError: the sanitizer could not parse the
            result. The target is left exactly as it was.
    """
    from subtitle_sanitizer import sanitize_ass_content, sanitize_srt_vtt_content
    from utils.atomic_write import atomic_write_bytes

    buffer = io.StringIO()
    subs.to_file(buffer, format_=fmt)
    data = buffer.getvalue().encode("utf-8")
    data = _repaired(data, fmt, output_path)

    sanitizer = sanitize_ass_content if fmt in ("ass", "ssa") else sanitize_srt_vtt_content
    try:
        data = sanitizer(data)
    except ValueError as exc:
        raise TranslatedOutputRejectedError(
            f"translation result for {output_path} failed the security check, not saved: {exc}"
        ) from exc

    # A translation of a short or cut-off source must not replace a full
    # subtitle of the target language either (Dagashi Kashi S02E02, prod 2026-11).
    from services.suspect_sidecars import dialogue_loss_against_existing

    dialogue_loss = dialogue_loss_against_existing(output_path, "", data)
    if dialogue_loss:
        raise TranslatedOutputRejectedError(
            f"translation result for {output_path} not saved — {dialogue_loss}"
        )

    atomic_write_bytes(output_path, data)
    _fire_after_translate(output_path)


def _repaired(data: bytes, fmt: str, output_path: str) -> bytes:
    """Plan B5 repair pass on the in-memory result; never aborts a translation."""
    try:
        if not getattr(get_settings(), "enable_subtitle_repair", True):
            return data
        from subtitle_repair import repair_bytes

        return repair_bytes(data, fmt=fmt)
    except Exception as exc:
        logger.warning("subtitle_repair on translate output skipped for %s: %s", output_path, exc)
        return data


def run_subtitle_repair(output_path: str) -> None:
    """Plan B5 — run subtitle repair on a freshly translated output file.

    Opt-outable via `enable_subtitle_repair` setting. Must never abort the
    translation — fall through on any error.

    Plan B6 — also fires the ``after_translate`` post-processing trigger
    once per translation. The translator flows now use
    ``save_translated_output``, which repairs in memory and fires the same
    trigger itself; this file-based variant remains for callers that already
    wrote their output.
    """
    try:
        if not getattr(get_settings(), "enable_subtitle_repair", True):
            return
        from subtitle_repair import repair_bytes

        ext = Path(output_path).suffix.lstrip(".") or "srt"
        data = Path(output_path).read_bytes()
        repaired = repair_bytes(data, fmt=ext)
        if repaired != data:
            Path(output_path).write_bytes(repaired)
    except Exception as exc:
        logger.warning("subtitle_repair on translate output skipped for %s: %s", output_path, exc)

    _fire_after_translate(output_path)


def _fire_after_translate(output_path: str) -> None:
    """Plan B6 — after_translate post-processing trigger, once per saved result.

    Fires on the shared thread pool; empty op list is a no-op.
    """
    try:
        from post_processing.config_store import get_trigger_ops

        op_ids = get_trigger_ops("after_translate")
        if op_ids:
            run_trigger(
                trigger="after_translate",
                op_ids=op_ids,
                context={
                    "subtitle_path": output_path,
                    "video_path": "",
                    "lang": "",
                    "score": 0,
                    "trigger": "after_translate",
                },
            )
    except Exception as exc:
        logger.warning("post_processing after_translate skipped for %s: %s", output_path, exc)


# Common English words that indicate a subtitle was not actually translated
ENGLISH_MARKER_WORDS = {
    "the",
    "and",
    "that",
    "have",
    "for",
    "not",
    "with",
    "you",
    "this",
    "but",
    "from",
    "they",
    "will",
    "what",
    "about",
}


def _get_whisper_fallback_min_score() -> int:
    """Read whisper_fallback_min_score from config_entries.

    Returns:
        int 0-100. 0 means disabled (only fall back on no results at all).
    """
    try:
        from db.config import get_config_entry

        value = get_config_entry("whisper_fallback_min_score")
        if value is None:
            return 0  # disabled by default
        n = int(value)
        return max(0, min(100, n))
    except Exception:
        return 0


def _is_whisper_enabled() -> bool:
    """Check if Whisper transcription is enabled in config."""
    try:
        from db.config import get_config_entry

        enabled = get_config_entry("whisper_enabled")
        return enabled is not None and enabled.lower() in ("true", "1", "yes")
    except Exception:
        return False


def _submit_whisper_job(mkv_path: str, arr_context: dict = None):
    """Submit a Whisper transcription job for the given media file.

    Case D is async: submits to the Whisper queue and returns a
    'whisper_pending' status. The queue worker handles transcription and
    can re-enter the translation pipeline after completion.

    Returns:
        Dict with status='whisper_pending' and job_id, or None if Whisper
        is not available.
    """
    try:
        import uuid

        from extensions import socketio
        from routes.whisper import _get_queue
        from whisper import get_whisper_manager

        manager = get_whisper_manager()
        backend = manager.get_active_backend()
        if not backend:
            logger.info("Case D: No Whisper backend configured")
            return None

        # Determine source language from config
        settings = get_settings()
        source_lang = settings.source_language or "ja"

        job_id = uuid.uuid4().hex
        queue = _get_queue()
        queue.submit(
            job_id=job_id,
            file_path=mkv_path,
            language=source_lang,
            source_language=source_lang,
            whisper_manager=manager,
            socketio=socketio,
        )

        logger.info(
            "Case D: Submitted Whisper job %s for %s (language: %s)",
            job_id,
            os.path.basename(mkv_path),
            source_lang,
        )

        return {
            "success": True,
            "status": "whisper_pending",
            "whisper_job_id": job_id,
            "message": f"Whisper transcription queued (job {job_id[:8]}...)",
            "stats": {"source": "whisper", "whisper_job_id": job_id},
        }
    except Exception as e:
        logger.warning("Case D: Failed to submit Whisper job: %s", e)
        return None


def _extract_series_id(arr_context):
    """Extract the glossary series key from arr_context.

    The Sonarr series id, or the owner key (negated id) of a standalone
    series — the key its per-series glossary entries are stored under.

    Returns:
        int or None: Series key if found, None otherwise
    """
    if not arr_context:
        return None

    from services.media_ids import series_key_for_item

    key = series_key_for_item(arr_context)
    if key is not None:
        return key

    # Try series.id (from webhook)
    series = arr_context.get("series", {})
    if isinstance(series, dict) and series.get("id"):
        return series["id"]

    return None


def _resolve_backend_for_context(arr_context, target_language):
    """Resolve translation backend and fallback chain from language profile.

    Uses the arr_context to determine which series/movie profile to use.
    Falls back to the default profile if no specific assignment exists.

    Args:
        arr_context: Dict with sonarr_series_id or radarr_movie_id (or None)
        target_language: Target language code (unused currently, for future per-lang backends)

    Returns:
        tuple: (translation_backend: str, fallback_chain: list[str])
    """
    from db.profiles import get_default_profile, get_profile_for_item

    profile = None
    if arr_context:
        # Sonarr/Radarr ids, or a standalone series/movie by its owner key.
        profile = get_profile_for_item(arr_context)

    if not profile:
        profile = get_default_profile()

    # Guard against EMPTY values, not just missing keys. An empty
    # translation_backend means "inherit the global default" (config_entries
    # translation_default_backend / translation_default_fallback). This turns
    # the empty-profile state from a bug into a first-class feature.
    prof_backend = profile.get("translation_backend")
    if prof_backend:
        primary = prof_backend
        prof_chain = [b for b in (profile.get("fallback_chain") or []) if b]
        fallback = next((b for b in prof_chain if b != primary), None)
    else:
        from db.config import get_config_entry

        primary = get_config_entry("translation_default_backend") or "ollama"
        fallback = get_config_entry("translation_default_fallback") or None
        if fallback == primary:
            fallback = None

    chain = [primary] + ([fallback] if fallback else [])
    return (primary, chain)


def _get_cache_config() -> tuple:
    """Read translation memory config from config_entries DB.

    Returns:
        (enabled: bool, similarity_threshold: float)
    """
    try:
        from db.config import get_config_entry

        enabled_val = get_config_entry("translation_memory_enabled")
        enabled = enabled_val is None or enabled_val.lower() not in ("false", "0", "no")
        threshold_val = get_config_entry("translation_memory_similarity_threshold")
        if threshold_val is not None:
            threshold = float(threshold_val)
            threshold = max(0.0, min(1.0, threshold))
        else:
            threshold = 1.0
        return enabled, threshold
    except Exception:
        return True, 1.0


def _get_quality_config():
    """Read translation quality scoring config from config_entries DB.

    Returns:
        (enabled: bool, threshold: int, max_retries: int)
        enabled -- whether LLM quality evaluation is active
        threshold -- minimum acceptable score (0-100); lines below this are retried
        max_retries -- maximum retry attempts per low-quality line
    """
    try:
        from db.config import get_config_entry

        enabled_val = get_config_entry("translation_quality_enabled")
        enabled = enabled_val is None or enabled_val.lower() not in ("false", "0", "no")
        threshold_val = get_config_entry("translation_quality_threshold")
        threshold = int(threshold_val) if threshold_val is not None else 50
        threshold = max(0, min(100, threshold))
        retries_val = get_config_entry("translation_quality_max_retries")
        max_retries = int(retries_val) if retries_val is not None else 2
        max_retries = max(0, min(5, max_retries))
        return enabled, threshold, max_retries
    except Exception:
        return True, 50, 2


def check_disk_space(path):
    """Check if there's enough free disk space."""
    stat = shutil.disk_usage(os.path.dirname(path))
    free_mb = stat.free / (1024 * 1024)
    if free_mb < MIN_FREE_SPACE_MB:
        raise RuntimeError(
            f"Insufficient disk space: {free_mb:.0f}MB free, need at least {MIN_FREE_SPACE_MB}MB"
        )


def find_external_source_sub(mkv_path):
    """Find an external source language subtitle file next to the MKV."""
    settings = get_settings()
    base = os.path.splitext(mkv_path)[0]

    # Check both ASS and SRT patterns for the source language
    all_patterns = settings.get_source_patterns("srt") + settings.get_source_patterns("ass")
    for pattern in all_patterns:
        path = base + pattern
        if os.path.exists(path):
            # DEBUG: runs per episode per scan (prod: thousands of lines a day).
            logger.debug("Found external source subtitle: %s", path)
            return path
    return None


# Filename modifiers of sidecars that hold only part of the dialogue.
_PARTIAL_MODIFIERS = frozenset({"forced", "signs", "sign", "foreign"})

# Bounded fallback source languages when the install has no candidate list.
# Common subtitle source languages, ordered by how often they carry a
# translatable original. The target language is always excluded at the call
# site. ``translator.core`` re-exports this for the provider search.
_FALLBACK_SOURCE_LANGUAGES = ("en", "ja", "zh", "ko", "es", "fr", "de", "pt", "it", "ru")


def source_language_candidates(settings, target_language=None):
    """The ordered list of languages a translation may start from.

    Profile/global source first, then ``auto_translate_source_languages``
    (or the built-in fallback when the setting is unusable), minus the
    target, de-duplicated. This is the one list every "which source?"
    decision consults — sidecars on disk, tracks in the container, provider
    searches — so a language outside it is never a translation source.
    """
    from config_language_data import normalize_language_code

    target = normalize_language_code(target_language or settings.target_language or "")
    configured = getattr(settings, "auto_translate_source_languages", None)
    if not isinstance(configured, list | tuple):
        configured = _FALLBACK_SOURCE_LANGUAGES
    ordered: list[str] = []
    for raw in [settings.source_language or "", *configured]:
        code = normalize_language_code(raw or "")
        if code and code != target and code not in ordered:
            ordered.append(code)
    return ordered


def find_any_source_sub(mkv_path, target_language=None, preferred_languages=None, allow_other=True):
    """The best external subtitle to translate FROM, or ``(None, None)``.

    The first of ``find_source_subs``.
    """
    found = find_source_subs(mkv_path, target_language, preferred_languages)
    return found[0] if found else (None, None)


def find_source_subs(mkv_path, target_language=None, preferred_languages=None):
    """Every external subtitle that may be translated FROM, best first.

    Unlike ``find_external_source_sub`` (which only matches the configured source
    language), this enables translating the missing target FROM a source sub
    that actually exists — as long as its language is one the install has
    listed as a candidate. ``preferred_languages`` is an ordered preference
    list — a sidecar in one of those languages wins (earliest preference
    first); when omitted it is ``source_language_candidates(settings)``. An
    explicit list may reorder the configured candidates but not extend them;
    only its first entry (the caller's own source language) is always allowed.
    Modifier-only sidecars (``.forced.srt``, ``.sdh.srt``) without a language
    token are ignored.

    A language outside the list is never used.
    Prod 2026-09-05: with no English sidecar present the old "any recognised
    language" fallback took ``sorted(found)[0]`` — Arabic, then Vietnamese —
    and 24 episodes were translated vi → de. ``find_any_source_sub`` still
    accepts ``allow_other`` for its callers; it no longer widens the search.

    A language can have several sidecars (``.eng.ass`` beside ``.en.srt``);
    all are listed, ASS before SRT, so a caller can pass over a signs track.

    Returns ``[(path, source_language), ...]``.
    """
    import glob as _glob

    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code

    settings = get_settings()
    target = normalize_language_code(target_language or settings.target_language)
    candidates = source_language_candidates(settings, target_language=target)
    prefs = [normalize_language_code(lang) for lang in (preferred_languages or []) if lang]
    if prefs:
        # The caller's first preference is its own (profile) source language
        # and always counts; the rest may only reorder the configured list,
        # never extend it.
        prefs = [lang for i, lang in enumerate(prefs) if i == 0 or lang in candidates]
    else:
        prefs = candidates
    base = os.path.splitext(mkv_path)[0]
    # A machine translation is never a source: translating it again stacks a
    # second model's errors on the first, and prod's German MTs were being fed
    # back in as "German originals" for English targets (2026-09-16).
    from services.mt_sidecars import machine_translation_paths

    machine_translated = machine_translation_paths(mkv_path)

    found: dict[str, list[str]] = {}  # lang -> paths, ASS first
    for fmt in ("ass", "srt"):
        # Escape the base so filename brackets (e.g. "[imdb-tt…]") aren't parsed
        # as glob character classes; the ".*.<fmt>" tail stays a real glob.
        for path in sorted(_glob.glob(f"{_glob.escape(base)}.*.{fmt}")):
            remainder = path[len(base) + 1 : -(len(fmt) + 1)]
            tag = remainder.split(".")[0].lower()
            if tag not in _REVERSE_LANGUAGE_TAGS:
                continue  # not a recognised language token
            lang = _REVERSE_LANGUAGE_TAGS[tag]
            if lang == target:
                continue
            if _PARTIAL_MODIFIERS.intersection(remainder.lower().split(".")[1:]):
                # ".en.forced.srt" / ".en.signs.ass" covers a few scenes; a
                # translation of it would be saved as the full target subtitle.
                continue
            if os.path.normcase(os.path.normpath(path)) in machine_translated:
                logger.debug("Skipping machine translation as a source: %s", path)
                continue
            found.setdefault(lang, []).append(path)

    # Honour the configured preference order; nothing outside it qualifies.
    ordered = [(path, lang) for lang in dict.fromkeys(prefs) for path in found.get(lang, [])]
    if ordered:
        # DEBUG: runs per episode per scan (prod: thousands of lines a day).
        logger.debug("Found preferred source subtitle (%s): %s", ordered[0][1], ordered[0][0])
    elif found:
        logger.debug(
            "Sidecars next to %s are in %s — none is a configured source language (%s)",
            mkv_path,
            sorted(found),
            prefs,
        )
    return ordered


def _skip_result(reason, output_path=None):
    """Create a skip result dict."""
    return {
        "success": True,
        "output_path": output_path,
        "stats": {"skipped": True, "reason": reason},
        "error": None,
    }


def _fail_result(error, reason=None):
    """Create a failure result dict.

    ``reason`` is an optional machine-readable marker for callers that must
    tell one kind of failure from another — above all "the source holds
    nothing to translate", which repeats identically on every attempt, from an
    environment fault, which does not. Matching on ``error`` would work until
    someone improves the wording.
    """
    result = {
        "success": False,
        "output_path": None,
        "stats": {},
        "error": error,
    }
    if reason is not None:
        result["reason"] = reason
    return result
