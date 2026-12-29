"""Use speech as a last source inside the existing translation job."""

import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from config import get_settings
from translator._helpers import _extract_series_id, _fail_result
from translator.srt_flow import translate_srt_from_file
from whisper.audio import normalize_audio_language, spoken_language

logger = logging.getLogger(__name__)


def _terms(series, target):
    """Short, approved source spellings only. Never send these hints to a remote ASR."""
    from translator.manager import _load_glossary_entries

    if series is None:
        return ""
    terms: dict[str, None] = {}
    for entry in _load_glossary_entries(series, target) or ():
        term = (entry.get("source_term") or "").strip()
        if (
            entry.get("approved", 1)
            and 1 < len(term) <= 35
            and all(c.isalnum() or c in " -'・" for c in term)
        ):
            terms[term] = None
        if len(terms) >= 12:
            break
    return ", ".join(terms)[:180]


def translate_speech(video, source, target, context):
    """Finish transcription and translation before the caller can retire a wanted row."""
    from db.repositories.series_audio import SeriesAudioRepository
    from extensions import socketio
    from whisper import get_whisper_manager
    from whisper.queue import JobStorageError, shared_queue

    language = normalize_audio_language(source)
    if not language or language == normalize_audio_language(target):
        return _fail_result("Set a distinct, supported source language for automatic Whisper")
    series = _extract_series_id(context)
    index = None
    if series is not None:
        index = SeriesAudioRepository().get_audio_track_pref(
            series, (context or {}).get("instance_name")
        )
    target_code = normalize_audio_language(target)
    try:
        if index is not None or getattr(get_settings(), "auto_translate_any_source", True):
            language = spoken_language(video, language, target_code, index)
    except RuntimeError:
        # The queue probes again and records why the file cannot be read.
        logger.warning("Unable to read the audio tracks of %s", video, exc_info=True)
    if language == target_code:
        return _fail_result("The pinned audio track is already in the target language")
    queue = shared_queue()
    try:
        job_id = queue.submit(
            job_id=uuid4().hex,
            file_path=video,
            language=language,
            source_language=language,
            whisper_manager=get_whisper_manager(),
            socketio=socketio,
            audio_track_index=index,
            automatic=True,
            glossary=_terms(series, target),
        )
    except JobStorageError:
        return _fail_result("Unable to store the Whisper job")
    from translator.target_guard import active_guard

    job = queue.take_finished(job_id)
    if job and job.status == "cancelled":
        return _fail_result("Transcription cancelled", reason="cancelled")
    if (guard := active_guard.get()) and (reason := guard.conflict()):
        return _fail_result(reason, reason="target_changed")
    if not job or job.status != "completed" or not job.result:
        return _fail_result((job.error if job else None) or "Whisper transcription incomplete")
    with TemporaryDirectory(prefix="sublarr-speech-source-") as directory:
        path = Path(directory, "speech.srt")
        path.write_text(job.result.srt_content, encoding="utf-8")
        result = translate_srt_from_file(
            video,
            str(path),
            source="whisper",
            target_language=target,
            arr_context=context,
            source_language=language,
            speech_limits=job.result.reading_limits,
        )
    if result.get("success"):
        output = result.get("output_path")
        if not output or not Path(output).is_file() or not Path(output).stat().st_size:
            return _fail_result("Whisper translation did not produce a subtitle")
        result["stats"]["whisper_job_id"] = job_id
    return result


def choose_source(
    video, source, target, context, *, fallback=None, score=None, path=None, language=None
):
    """Apply one score policy on immediate and deferred provider paths."""
    from translator._helpers import _get_whisper_fallback_min_score
    from translator.target_guard import protect_target

    if fallback:
        threshold = _get_whisper_fallback_min_score()
        if not threshold:
            return fallback()
        if score is None and path and language:
            from services.foreign_tracks.sidecars import provider_source_score

            score = provider_source_score(video, language, path)
        if score is None or score >= threshold:
            return fallback()

    with protect_target(video, target, allow_rejected=True) as guard:
        if reason := guard.conflict():
            return _fail_result(reason, reason="target_changed")
        speech = translate_speech(video, source, target, context)
        if speech["success"] or speech.get("reason") in {"cancelled", "target_changed"}:
            return speech
        if reason := guard.conflict():
            return _fail_result(reason, reason="target_changed")
        if not fallback:
            return speech
        result = fallback()
        if not result.get("success") and (reason := guard.conflict()):
            return _fail_result(reason, reason="target_changed")
        return result
