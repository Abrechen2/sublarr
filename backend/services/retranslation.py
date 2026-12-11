"""Service: re-queue a wanted item for translation."""

from __future__ import annotations

import logging
import os
import threading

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

    fmt = stats.get("format") or ("ass" if output_path.endswith(".ass") else "srt")

    from services.mt_provisional import finalize_translation

    finalize_translation(item_id, item, output_path, target_lang, fmt)


def retranslate_item(item_id: int) -> str | None:
    """Create a translation job for *item_id*. Returns job_id or None on error.

    Verifies the media file exists and is within the configured media path,
    removes any existing translated sidecar files, then starts a background
    translation thread.
    """
    from config import get_settings
    from db.jobs import create_job
    from db.wanted import get_wanted_item
    from events import emit_event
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

    # Move this item's translated sidecars (its language, not the global
    # default — #254) into the trash so re-translation starts clean; they stay
    # restorable. One that cannot be moved stays, and nothing is retranslated
    # (the new file would overwrite it).
    from services.trash_actions import trash_replaced_targets
    from translator.target_resolution import TRANSLATE_TO_KEY, target_sidecar_patterns
    from wanted_search.process import _build_arr_context

    base = os.path.splitext(file_path)[0]
    kept = trash_replaced_targets(
        [base + p for fmt in ("ass", "srt") for p in target_sidecar_patterns(target_lang, fmt)]
    )
    if kept:
        logger.warning(
            "retranslate_item: %s stays, item %s not retranslated: %s",
            kept[0][0],
            item_id,
            kept[0][1],
        )
        return None

    new_job = create_job(
        file_path,
        force=True,
        arr_context={**_build_arr_context(item), TRANSLATE_TO_KEY: target_lang},
    )

    from flask import current_app as _current_app

    _app = _current_app._get_current_object()

    def _run():
        with _app.app_context():
            result = run_job(new_job)
            # Flag the re-translated output as machine_translation and keep the
            # wanted item provisional per profile (parity with the wanted_search
            # translate paths). No-op on skips/failures.
            _finalize_retranslation(item_id, item, target_lang, result)
            emit_event(
                "translation_complete",
                {
                    "file_path": file_path,
                    "job_id": new_job["id"],
                },
            )

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

    return new_job["id"]
