"""Service: re-queue a wanted item for translation."""

from __future__ import annotations

import logging
import os
import threading

from services.retranslation_targets import RetranslationTargets, TargetConflictError
from services.translation_jobs import run_job

logger = logging.getLogger(__name__)


def _finalize_retranslation(
    item_id: int, item: dict, target_lang: str, result: dict | None
) -> None:
    """Flag a re-translated output as MT + set the wanted item provisional.

    Mirrors what the wanted_search translate-completion sites do via
    ``services.mt_provisional.finalize_translation``. Only fires on a genuine
    machine translation: a successful, non-skipped result that produced an
    output path. Skips (target already exists, or a provider ASS downloaded in
    Case B1 — both return skipped results) and failures leave the wanted item
    untouched and record no MT row.
    """
    if not result or not result.get("success"):
        return
    stats = result.get("stats") or {}
    if stats.get("skipped"):
        return
    output_path = result.get("output_path")
    if not output_path:
        return

    fmt = stats.get("format") or ("ass" if output_path.lower().endswith(".ass") else "srt")

    from services.mt_provisional import finalize_translation

    finalize_translation(item_id, item, output_path, target_lang, fmt)


def start_retranslation(
    file_path: str, target_lang: str, context: dict, item: dict | None, *, run, submit
) -> str | None:
    """Queue a guarded job for both the single and wanted-batch entry points."""
    from flask import current_app

    from db.jobs import cancel_job, create_job, update_job
    from events import emit_event
    from translator.target_resolution import TRANSLATE_TO_KEY

    app = current_app._get_current_object()
    targets = RetranslationTargets(file_path, target_lang)
    targets.stage()
    pending = None

    def _run():
        with app.app_context():
            result = None
            try:
                if targets.changed():
                    logger.warning("Subtitle changed while retranslation %s was waiting", job["id"])
                    cancel_job(job["id"])
                else:
                    with targets.guard():
                        result = run(job)
            finally:
                installed = targets.finish(result)
            if installed:
                if item:
                    _finalize_retranslation(item["id"], item, target_lang, result)
            elif (
                result and result.get("success") and not (result.get("stats") or {}).get("skipped")
            ):
                # run_job recorded a success, but no replacement materialized.
                update_job(job["id"], "failed", error="No translated subtitle was written")
            emit_event("translation_complete", {"file_path": file_path, "job_id": job["id"]})

    def _cancelled(future):
        if future.cancelled():
            with app.app_context():
                targets.finish(None)
                cancel_job(job["id"])

    try:
        pending = create_job(
            file_path, force=True, arr_context={**context, TRANSLATE_TO_KEY: target_lang}
        )
        if not pending or not pending.get("id"):
            targets.finish(None)
            return None
        job = pending
        future = submit(_run)
        if future is not None:
            future.add_done_callback(_cancelled)
        return job["id"]
    except Exception:
        targets.finish(None)
        logger.exception("Could not start retranslation for %s", file_path)
        if pending and pending.get("id"):
            update_job(pending["id"], "failed", error="Could not start retranslation")
        return None


def retranslate_item(item_id: int) -> str | None:
    """Create a translation job for *item_id*. Returns job_id or None on error.

    Verifies the media file exists and is within the configured media path,
    stages any existing translated sidecar files, then starts a background
    translation thread.
    """
    from config import get_settings
    from db.wanted import get_wanted_item
    from security_utils import is_safe_path

    item = get_wanted_item(item_id)
    if not item:
        return None
    from services.standalone_library import wanted_item_path_refusal

    if wanted_item_path_refusal(item):
        return None

    file_path = item.get("file_path") or item.get("path")
    if not file_path or not os.path.exists(file_path):
        return None

    settings = get_settings()
    if not is_safe_path(file_path, settings.media_path):
        logger.warning("retranslate_item: path traversal rejected for item %s", item_id)
        return None

    target_lang = item.get("target_language") or settings.target_language

    from wanted_search.process import _build_arr_context

    def submit(work):
        threading.Thread(target=work, daemon=True).start()

    try:
        return start_retranslation(
            file_path, target_lang, _build_arr_context(item), item, run=run_job, submit=submit
        )
    except TargetConflictError as exc:
        logger.warning("Cannot stage retranslation of item %s: %s", item_id, exc)
        return None
