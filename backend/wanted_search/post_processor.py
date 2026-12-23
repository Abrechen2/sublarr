"""Post-processing helpers for wanted search results.

Extracted from wanted_search/process.py — contains helpers that run
after a subtitle is downloaded: auto-sync, forced-subtitle handling,
and interactive download of specific provider results.
"""

import logging
import os
import re
from types import SimpleNamespace

import decision_log
from config import get_settings
from config_language_data import language_name
from db.jobs import create_job, record_stat, update_job
from db.providers import record_subtitle_download
from db.wanted import delete_wanted_item, get_wanted_item, update_wanted_status
from error_handler import DuplicateSubtitleError
from providers import get_provider_manager
from providers.base import SubtitleFormat
from services.media_ids import movie_key_for_item, series_key_for_item
from translator import get_forced_output_path
from wanted_search.metadata import build_query_from_wanted

logger = logging.getLogger(__name__)

# A language tag ("de", "eng", "pt-BR", "zh-Hant-TW", "es-419"). The value comes
# from the request and is spliced into the sidecar name (<base>.<lang>.<ext>),
# so anything else — "../../Other/Show/x" — is refused rather than written.
_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}\Z")


def _try_auto_sync(
    subtitle_path: str,
    video_path: str,
    settings,
    *,
    item_id: int,
    target_language: str,
    item: dict | None = None,
) -> None:
    """Queue a sync job if auto_sync_after_download is enabled.

    Only ffsubsync is supported for auto-sync (alass requires a reference track).
    Errors are logged but never propagated — sync is best-effort.

    This used to run ffsubsync right here, on the search thread. It cannot:
    `sync_with_ffsubsync` caps a single run at 600s and cannot be interrupted
    once started, so one item could hold a `wanted_search` tick for ten
    minutes — against a cancel grace sized for the "6-143s" this comment used
    to claim. Three consecutive prod sweeps ended `timeout_abandoned` on it
    (2026-08-15/16). The drain worker owns the expensive part now; the search
    only records that it is due, which is the same move that took sidecar
    translation off this path in 1.11.3.

    Both paths are written to the row. The video cannot be resolved from the
    wanted item later: two of the four call sites delete the item on the very
    next line.
    """
    if not getattr(settings, "auto_sync_after_download", False):
        return
    engine = getattr(settings, "auto_sync_engine", "ffsubsync")
    if engine != "ffsubsync":
        logger.warning(
            "Auto-sync: alass requires a reference track — skipping auto-sync for %s", subtitle_path
        )
        return
    if not subtitle_path or not os.path.isfile(subtitle_path):
        logger.warning("Auto-sync skipped: subtitle path does not exist on disk: %s", subtitle_path)
        return
    if not os.path.isfile(video_path):
        logger.warning("Auto-sync skipped: video path does not exist on disk: %s", video_path)
        return
    # No abort check here any more. Enqueueing is a single INSERT, so there is
    # nothing left worth refusing to start — and refusing would silently drop
    # the sync instead of deferring it, which is what the old inline version
    # had to do.
    try:
        from db.models.core import SubtitleAutomationQueueEntry
        from db.repositories.subtitle_automation_queue import (
            SubtitleAutomationQueueRepository,
        )

        queued = SubtitleAutomationQueueRepository().enqueue(
            only_new=True,
            wanted_item_id=item_id,
            file_path=subtitle_path,
            video_path=video_path,
            target_language=target_language,
            task_type=SubtitleAutomationQueueEntry.TASK_AUTO_SYNC,
            series_key=series_key_for_item(item),
            radarr_movie_id=movie_key_for_item(item),
        )
        if queued is None:
            return
        logger.info("Auto-sync: queued %s against %s", subtitle_path, video_path)
    except Exception as e:
        # A queue that is unavailable must not cost us the download that just
        # succeeded — the sidecar is already on disk and usable, only its
        # timing correction is lost.
        logger.error("Auto-sync could not be queued for %s: %s", subtitle_path, e)


def _try_auto_combine(item, video_path: str) -> None:
    """Fire automatic per-profile combine after a subtitle landed for a video.

    Best-effort — ``maybe_auto_combine`` never raises, but keep the call guarded
    so a lazy-import hiccup can never break the download pipeline.
    """
    try:
        from services.combine_service import maybe_auto_combine

        maybe_auto_combine(video_path, item=item)
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("auto-combine hook failed for %s: %s", video_path, exc)


def _fmt_name(fmt) -> str:
    """A format filter's extension; "ass" when the search ran without one."""
    return fmt.value if fmt else "ass"


def _forced_query(item, language, profile_filters):
    """The [Forced] item's query: forced or signs only, under the item's profile."""
    query = build_query_from_wanted(item)
    query.languages = [language]
    query.forced_only = True
    query.prefer_signs = bool(profile_filters.get("prefer_signs"))
    # The same provider list, scoring preset and HI rule as the regular item.
    query.allowed_providers = list(profile_filters.get("enabled_providers") or [])
    query.scoring_preset = profile_filters.get("scoring_preset", "") or ""
    query.hi_preference = profile_filters.get("hi_preference", "include")
    return query


def _process_forced_wanted_item(item, item_id, item_lang, manager, profile_filters=None):
    """Process a forced wanted item: search with forced_only, download, skip translation.

    Forced subtitles are download-only (no translation per research recommendation).
    Saves to the forced output path (.lang.forced.ext).

    Returns:
        dict: {wanted_id, status, output_path, provider, error}
    """
    file_path = item["file_path"]

    # Build forced query
    pf = profile_filters or {}
    query = _forced_query(item, item_lang, pf)
    # "Prefer signs & songs" ranks by kind across formats (a signs SRT beats a
    # forced ASS), so it searches once; otherwise ASS first, then SRT.
    formats = (None,) if pf.get("prefer_signs") else (SubtitleFormat.ASS, SubtitleFormat.SRT)

    # Try target language forced ASS first, then forced SRT
    for fmt in formats:
        try:
            result = manager.search_and_download_best(query, format_filter=fmt)
            if result and result.content:
                ext = (
                    result.format.value
                    if result.format != SubtitleFormat.UNKNOWN
                    else _fmt_name(fmt)
                )
                output_path = get_forced_output_path(file_path, fmt=ext, target_language=item_lang)
                try:
                    # save_subtitle may rewrite the extension when actual format
                    # differs from the requested one — always use the return.
                    saved_path = manager.save_subtitle(
                        result,
                        output_path,
                        series_id=series_key_for_item(item),
                        movie_id=movie_key_for_item(item),
                        instance_name=item.get("instance_name"),
                    )
                    record_subtitle_download(
                        result.provider_name,
                        result.subtitle_id,
                        item_lang,
                        result.format.value if result.format.value != "unknown" else _fmt_name(fmt),
                        file_path,
                        result.score,
                        score_breakdown=result.score_breakdown,
                        subtitle_type=result.kind,
                    )
                    logger.info(
                        "Wanted %d: Forced subtitle downloaded from %s, skipping translation",
                        item_id,
                        result.provider_name,
                    )
                    delete_wanted_item(item_id)
                    return {
                        "wanted_id": item_id,
                        "status": "found",
                        "output_path": saved_path,
                        "provider": result.provider_name,
                        "forced": True,
                    }
                except DuplicateSubtitleError as dup_err:
                    logger.info(
                        "Wanted %d: Duplicate forced subtitle skipped, already at %s",
                        item_id,
                        dup_err.existing_path,
                    )
                    delete_wanted_item(item_id)
                    return {
                        "wanted_id": item_id,
                        "status": "duplicate_skipped",
                        "output_path": dup_err.existing_path,
                        "provider": result.provider_name,
                        "forced": True,
                    }
                except (OSError, RuntimeError) as save_error:
                    logger.error(
                        "Wanted %d: Failed to save forced subtitle from %s: %s",
                        item_id,
                        result.provider_name,
                        save_error,
                    )
                    # Try next format
                    continue
        except Exception as e:
            logger.warning(
                "Wanted %d: Forced %s search failed: %s", item_id, _fmt_name(fmt), e, exc_info=True
            )

    # Also try source language forced subtitles (download-only, no translation)
    from wanted_search.process import _item_source_language

    source_lang = _item_source_language(item, get_settings())  # #80: the profile's direction
    source_query = _forced_query(item, source_lang, pf)

    for fmt in formats:
        try:
            result = manager.search_and_download_best(source_query, format_filter=fmt)
            if result and result.content:
                ext = (
                    result.format.value
                    if result.format != SubtitleFormat.UNKNOWN
                    else _fmt_name(fmt)
                )
                output_path = get_forced_output_path(
                    file_path, fmt=ext, target_language=source_lang
                )
                try:
                    # save_subtitle may rewrite the extension when actual format
                    # differs from the requested one — always use the return.
                    saved_path = manager.save_subtitle(
                        result,
                        output_path,
                        series_id=series_key_for_item(item),
                        movie_id=movie_key_for_item(item),
                        instance_name=item.get("instance_name"),
                    )
                    record_subtitle_download(
                        result.provider_name,
                        result.subtitle_id,
                        source_lang,
                        result.format.value if result.format.value != "unknown" else _fmt_name(fmt),
                        file_path,
                        result.score,
                        score_breakdown=result.score_breakdown,
                        subtitle_type=result.kind,
                    )
                    logger.info(
                        "Wanted %d: Forced subtitle (source lang) downloaded from %s, skipping translation",
                        item_id,
                        result.provider_name,
                    )
                    delete_wanted_item(item_id)
                    return {
                        "wanted_id": item_id,
                        "status": "found",
                        "output_path": saved_path,
                        "provider": result.provider_name,
                        "forced": True,
                    }
                except DuplicateSubtitleError as dup_err:
                    logger.info(
                        "Wanted %d: Duplicate forced subtitle (source) skipped, already at %s",
                        item_id,
                        dup_err.existing_path,
                    )
                    delete_wanted_item(item_id)
                    return {
                        "wanted_id": item_id,
                        "status": "duplicate_skipped",
                        "output_path": dup_err.existing_path,
                        "provider": result.provider_name,
                        "forced": True,
                    }
                except (OSError, RuntimeError) as save_error:
                    logger.error(
                        "Wanted %d: Failed to save forced subtitle (source) from %s: %s",
                        item_id,
                        result.provider_name,
                        save_error,
                    )
                    # Try next format
                    continue
        except Exception as e:
            logger.warning(
                "Wanted %d: Forced source %s search failed: %s",
                item_id,
                _fmt_name(fmt),
                e,
                exc_info=True,
            )

    # No forced subtitle found — a genuine provider miss, exactly like the
    # non-forced no-result exit in ``_run_search_steps``: charge the search
    # budget and let the tri-state escalation (backoff → slow-mode →
    # unsourceable) govern retries. The old terminal ``'failed'`` write made
    # every forced item a dead row after one empty search, because the
    # scheduled selector only ever fetches ``status='wanted'``.
    from services.wanted_search_runner import record_search_outcome

    update_wanted_status(item_id, "wanted")
    record_search_outcome(item_id, kind="no_result")
    return {
        "wanted_id": item_id,
        "status": "not_found",
        "reason": "No forced subtitle found from any provider",
        "forced": True,
    }


def download_specific_for_item(
    item_id: int,
    provider_name: str,
    subtitle_id: str,
    language: str,
    translate: bool,
) -> dict:
    """Download a specific subtitle result and optionally translate it (see below).

    Runs in its own decision log so the download keeps its details for a
    later repair, like an automatic one.
    """
    with decision_log.session({"id": item_id}, "manual"):
        return _download_specific_for_item(item_id, provider_name, subtitle_id, language, translate)


def _download_specific_for_item(
    item_id: int,
    provider_name: str,
    subtitle_id: str,
    language: str,
    translate: bool,
) -> dict:
    """Download a specific subtitle result and optionally translate it.

    Re-searches providers to find the specific result by provider_name + subtitle_id,
    downloads it, saves it to disk, and optionally runs the translation pipeline.
    When translate=True and language != item_lang, the subtitle is saved as a
    temporary source file and the translation pipeline is triggered.

    Returns:
        dict: {success, path, format, translated, error}
    """
    if not isinstance(language, str) or not _LANGUAGE_TAG_RE.match(language):
        return {"success": False, "error": "Invalid language code"}

    item = get_wanted_item(item_id)
    if not item:
        return {"success": False, "error": "Item not found"}
    from services.standalone_library import wanted_item_path_refusal

    refusal = wanted_item_path_refusal(item)
    if refusal:
        return {"success": False, "error": refusal}

    settings = get_settings()
    item_lang = item.get("target_language") or settings.target_language
    manager = get_provider_manager()
    file_path = item["file_path"]

    # Build query for the given language and re-search to find the specific result
    query = build_query_from_wanted(item)
    query.languages = [language]

    try:
        # early_exit=False: must scan all results to find the exact subtitle_id
        results = manager.search(query, early_exit=False)
    except Exception as e:
        logger.error("Search failed during download_specific for wanted %d: %s", item_id, e)
        return {"success": False, "error": f"Search failed: {e}"}

    target_result = None
    for r in results:
        if (
            r.provider_name == provider_name
            and r.subtitle_id == subtitle_id
            and r.language == language
        ):
            target_result = r
            break

    recovered = False
    if not target_result:
        provider = manager.get_provider(provider_name)
        if provider is not None:
            try:
                recovered_result = provider.result_for_download(subtitle_id, language)
            except Exception as exc:
                # Many providers cannot rebuild a result from its ID alone.
                # Keep the existing not-found response for those providers.
                logger.info(
                    "Could not rehydrate %s/%s for manual download: %s",
                    provider_name,
                    subtitle_id,
                    exc,
                )
            else:
                recovered_identity = (
                    getattr(recovered_result, "provider_name", None),
                    getattr(recovered_result, "subtitle_id", None),
                    getattr(recovered_result, "language", None),
                )
                requested_identity = (provider_name, subtitle_id, language)
                if recovered_identity == requested_identity:
                    target_result = recovered_result
                    recovered = True
                else:
                    logger.warning(
                        "Rejected rehydrated result for %s/%s: identity %r did not match request",
                        provider_name,
                        subtitle_id,
                        recovered_identity,
                    )

    if not target_result:
        return {"success": False, "error": f"Result not found: {provider_name}/{subtitle_id}"}

    content = manager.download(target_result)
    if content is None:
        return {"success": False, "error": "Download failed"}
    if recovered and not target_result.forced:
        # A result rebuilt from its id carries no track metadata, so a signs
        # & songs pick would read as full and settle the regular item.
        from forced_detection import content_kind_mismatch

        full_query = SimpleNamespace(full_only=True, forced_only=False)
        if content_kind_mismatch(target_result, content, full_query):
            target_result.forced = True
    decision_log.selected(target_result)

    from translator import get_output_path_for_lang

    fmt_ext = target_result.format.value if target_result.format.value != "unknown" else "srt"
    # A forced or signs & songs pick is saved as .lang.forced.ext and only
    # settles a [Forced] item; a full pick only settles the regular one.
    satisfies_item = target_result.forced == (item.get("subtitle_type") == "forced")

    # When translate=True and we have a non-target language: save + translate
    if translate and language != item_lang and target_result.forced:
        return {
            "success": False,
            "error": "Forced and signs & songs subtitles are saved as they are, not translated",
        }
    if translate and language != item_lang:
        base = os.path.splitext(file_path)[0]
        tmp_source_path = f"{base}.{language}.{fmt_ext}"
        from wanted_search.source_retention import (
            disposable_source,
            existing_sources,
            remove_temporary_source,
        )

        preexisting = existing_sources(tmp_source_path)

        try:
            actual_source_path = manager.save_subtitle(
                target_result,
                tmp_source_path,
                series_id=series_key_for_item(item),
                movie_id=movie_key_for_item(item),
                instance_name=item.get("instance_name"),
            )
            temporary = disposable_source(
                actual_source_path, language, settings, preexisting=preexisting, item=item
            )
            record_subtitle_download(
                provider_name,
                subtitle_id,
                language,
                fmt_ext,
                file_path,
                target_result.score,
                score_breakdown=target_result.score_breakdown,
            )
        except DuplicateSubtitleError as dup_err:
            # existing_path is a PRE-EXISTING file on disk (often the user's
            # own sidecar) — it must never be deleted as "temp cleanup".
            actual_source_path = dup_err.existing_path
            temporary = None
        except (OSError, RuntimeError) as e:
            return {"success": False, "error": f"Failed to save subtitle: {e}"}

        from wanted_search.process import _build_arr_context

        arr_context = _build_arr_context(item)

        # Create a translation job so it appears in Activity/Queue
        job = create_job(file_path, force=False, arr_context=arr_context or None)
        update_job(job["id"], "running")
        try:
            if actual_source_path.lower().endswith((".ass", ".ssa")):
                from services.live_activity import track
                from translator import _translate_external_ass

                with track("translation", file_path, job_id=job["id"], target=item_lang):
                    translate_result = _translate_external_ass(
                        file_path,
                        actual_source_path,
                        target_language=item_lang,
                        target_language_name=language_name(item_lang),
                        arr_context=arr_context or None,
                    )
            else:
                from services.live_activity import track
                from translator import translate_srt_from_file

                with track("translation", file_path, job_id=job["id"], target=item_lang):
                    translate_result = translate_srt_from_file(
                        file_path,
                        actual_source_path,
                        source="provider_interactive",
                        target_language=item_lang,
                        arr_context=arr_context or None,
                    )
        except Exception as e:
            error_msg = str(e)
            logger.error(
                "Translation failed in download_specific for wanted %d: %s",
                item_id,
                error_msg,
                exc_info=True,
            )
            update_job(job["id"], "failed", error=error_msg)
            record_stat(success=False)
            try:
                remove_temporary_source(actual_source_path, temporary)
            except OSError as cleanup_err:
                logger.debug("Temp file cleanup failed: %s", cleanup_err)
            return {"success": False, "error": f"Translation failed: {error_msg}"}

        # Only delete the source file if this run created it — the duplicate
        # branch above rebinds actual_source_path to a pre-existing user file.
        try:
            remove_temporary_source(actual_source_path, temporary)
        except OSError as e:
            logger.debug("Temp file cleanup failed: %s", e)

        if not translate_result or not translate_result.get("success"):
            err = (
                translate_result.get("error", "Translation failed")
                if translate_result
                else "Translation failed"
            )
            update_job(job["id"], "failed", result=translate_result, error=err)
            record_stat(success=False)
            return {"success": False, "error": err}

        status = "completed"
        update_job(job["id"], status, result=translate_result, error=translate_result.get("error"))
        s = translate_result.get("stats", {})
        record_stat(
            success=True,
            skipped=s.get("skipped", False),
            fmt=s.get("format", ""),
            source=s.get("source", ""),
        )
        out = translate_result.get("output_path")

        from services.mt_provisional import finalize_translation

        mt_fmt = "ass" if str(out).lower().endswith(".ass") else "srt"
        finalize_translation(item_id, item, out, item_lang, mt_fmt)

        if out:
            # `item_lang`, not `language`: what landed on disk here is the
            # translation, not the source that was downloaded to make it.
            _try_auto_sync(
                out, file_path, settings, item_id=item_id, target_language=item_lang, item=item
            )
        _try_auto_combine(item, file_path)
        return {
            "success": True,
            "path": out,
            "format": mt_fmt,
            "translated": True,
        }

    # Download only (no translation)
    if target_result.forced:
        output_path = get_forced_output_path(file_path, fmt=fmt_ext, target_language=language)
    else:
        output_path = get_output_path_for_lang(file_path, fmt_ext, language)
    try:
        actual_path = manager.save_subtitle(
            target_result,
            output_path,
            series_id=series_key_for_item(item),
            movie_id=movie_key_for_item(item),
            instance_name=item.get("instance_name"),
        )
        record_subtitle_download(
            provider_name,
            subtitle_id,
            language,
            fmt_ext,
            file_path,
            target_result.score,
            score_breakdown=target_result.score_breakdown,
            subtitle_type=target_result.kind,
        )
    except DuplicateSubtitleError as dup_err:
        if satisfies_item:
            delete_wanted_item(item_id)
        _try_auto_sync(
            dup_err.existing_path,
            file_path,
            settings,
            item_id=item_id,
            target_language=language,
            item=item,
        )
        _try_auto_combine(item, file_path)
        return {
            "success": True,
            "path": dup_err.existing_path,
            "format": fmt_ext,
            "translated": False,
            "duplicate_skipped": True,
            "kind": target_result.kind,
        }
    except (OSError, RuntimeError) as e:
        return {"success": False, "error": f"Failed to save subtitle: {e}"}

    if satisfies_item:
        delete_wanted_item(item_id)
    _try_auto_sync(
        actual_path, file_path, settings, item_id=item_id, target_language=language, item=item
    )
    _try_auto_combine(item, file_path)
    return {
        "success": True,
        "path": actual_path,
        "format": fmt_ext,
        "translated": False,
        "kind": target_result.kind,
    }
