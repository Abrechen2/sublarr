"""Re-translation endpoints — /retranslate/status, /retranslate/<id>, /retranslate/batch."""

import logging
import os

from flask import current_app, jsonify

from events import emit_event
from extensions import socketio
from routes.translate import bp
from routes.translate._helpers import _is_translation_enabled, _run_job
from security_utils import is_safe_path
from services.background_tasks import submit_background

logger = logging.getLogger(__name__)


@bp.route("/retranslate/status", methods=["GET"])
def retranslate_status():
    """Get re-translation status: current config hash and outdated file count.
    ---
    get:
      tags:
        - Translate
      summary: Get re-translation status
      description: Returns the current translation config hash and count of files translated with an older config.
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Re-translation status
          content:
            application/json:
              schema:
                type: object
                properties:
                  current_hash:
                    type: string
                  outdated_count:
                    type: integer
                  ollama_model:
                    type: string
                  target_language:
                    type: string
    """
    from config import get_settings
    from db.jobs import get_outdated_jobs_count

    s = get_settings()
    current_hash = s.get_translation_config_hash()
    outdated = get_outdated_jobs_count(current_hash)

    return jsonify(
        {
            "current_hash": current_hash,
            "outdated_count": outdated,
            "ollama_model": s.ollama_model,
            "target_language": s.target_language,
        }
    )


@bp.route("/retranslate/<int:job_id>", methods=["POST"])
def retranslate_single(job_id):
    """Re-translate a single item (deletes old sub, forces re-translation).
    ---
    post:
      tags:
        - Translate
      summary: Re-translate single item
      description: Deletes existing translated subtitle and forces re-translation with current config. Accepts job ID or wanted item ID.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: job_id
          required: true
          schema:
            type: integer
          description: Job ID or wanted item ID
      responses:
        202:
          description: Re-translation started
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  job_id:
                    type: string
                  file_path:
                    type: string
        404:
          description: Item or file not found
    """
    from config import get_settings
    from db.jobs import create_job, get_job
    from db.wanted import get_wanted_item

    wanted_item = None
    job = get_job(str(job_id))
    if not job:
        # Try as wanted item ID
        wanted_item = get_wanted_item(job_id)
        if not wanted_item:
            return jsonify({"error": "Item not found"}), 404
        from services.standalone_library import wanted_item_path_refusal

        refusal = wanted_item_path_refusal(wanted_item)
        if refusal:
            return jsonify({"error": refusal}), 400
        file_path = wanted_item["file_path"]
    else:
        file_path = job["file_path"]

    if not os.path.exists(file_path):
        return jsonify({"error": f"File not found: {file_path}"}), 404

    # Security: ensure file_path is under the configured media_path
    if not is_safe_path(file_path, get_settings().media_path):
        return jsonify({"error": "file_path must be under the configured media_path"}), 403

    if not _is_translation_enabled():
        return jsonify({"error": "Translation is disabled in configuration"}), 503

    # The language to replace: the wanted row's own, else the one the profile
    # governing the file resolves to — never the hidden global default (#254).
    from translator.target_resolution import (
        TRANSLATE_TO_KEY,
        resolve_translation_target,
        target_sidecar_patterns,
    )

    if wanted_item and wanted_item.get("target_language"):
        target_code = wanted_item["target_language"]
    else:
        target_code = resolve_translation_target(file_path, (job or {}).get("arr_context")).code

    # Move the existing translation into the trash (restorable, undoable from
    # the history). One that cannot be moved stays, and nothing is retranslated.
    from services.trash_actions import trash_replaced_targets

    base = os.path.splitext(file_path)[0]
    kept = trash_replaced_targets(
        [base + p for fmt in ("ass", "srt") for p in target_sidecar_patterns(target_code, fmt)]
    )
    if kept:
        logger.warning("Re-translate: %s stays, not retranslating: %s", kept[0][0], kept[0][1])
        return jsonify(
            {
                "error": "The existing translation could not be moved to the trash; "
                "nothing was changed.",
                "paths": [path for path, _why in kept],
            }
        ), 409

    # Re-translate with force
    context = dict((job or {}).get("arr_context") or {})
    if wanted_item:
        from wanted_search.process import _build_arr_context

        context.update(_build_arr_context(wanted_item))
    context[TRANSLATE_TO_KEY] = target_code
    new_job = create_job(file_path, force=True, arr_context=context)
    _app = current_app._get_current_object()

    def _run():
        with _app.app_context():
            result = _run_job(new_job)
            # When called with a wanted-item ID (not an existing job ID), the
            # wanted row must be resolved on success — otherwise it sits in
            # "wanted" forever even though its target subtitle now exists on
            # disk (this was reachable in prod: /retranslate never touched
            # wanted_items at all). Reuses the same finalize helper the
            # /wanted/batch-translate path already relies on, so both entry
            # points flag MT output and set provisional status identically.
            if wanted_item:
                from services.retranslation import _finalize_retranslation

                _finalize_retranslation(wanted_item["id"], wanted_item, target_code, result)
            emit_event(
                "translation_complete",
                {
                    "file_path": file_path,
                    "job_id": new_job["id"],
                },
            )

    submit_background(_run)

    return jsonify(
        {
            "status": "started",
            "job_id": new_job["id"],
            "file_path": file_path,
        }
    ), 202


@bp.route("/retranslate/batch", methods=["POST"])
def retranslate_batch():
    """Re-translate all outdated items (async with WebSocket progress).
    ---
    post:
      tags:
        - Translate
      summary: Batch re-translate outdated items
      description: >
        Re-translates all items that were translated with an older config hash.
        Progress is emitted via WebSocket (retranslation_progress event).
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Nothing to re-translate
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  count:
                    type: integer
        202:
          description: Batch re-translation started
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  total:
                    type: integer
    """
    from config import get_settings
    from db.jobs import get_outdated_jobs, update_job
    from services.trash_actions import trash_replaced_targets
    from translator import translate_file
    from translator.target_resolution import resolve_translation_target, target_sidecar_patterns

    if not _is_translation_enabled():
        return jsonify({"error": "Translation is disabled in configuration"}), 503

    s = get_settings()
    current_hash = s.get_translation_config_hash()
    outdated = get_outdated_jobs(current_hash)

    if not outdated:
        return jsonify({"status": "nothing_to_do", "count": 0})

    total = len(outdated)
    _app = current_app._get_current_object()

    def _run_retranslate():
        with _app.app_context():
            processed = 0
            succeeded = 0
            failed = 0

            from services.standalone_library import wanted_item_path_refusal

            for job in outdated:
                file_path = job["file_path"]
                context = job.get("arr_context") or {}
                if wanted_item_path_refusal({**context, "file_path": file_path}):
                    processed += 1
                    failed += 1
                    continue
                if not os.path.exists(file_path):
                    processed += 1
                    failed += 1
                    continue

                # Trash the existing target subs of the language this file's
                # profile translates into (#254), then translate into it. A
                # target that cannot be trashed stays: that file is skipped.
                target = resolve_translation_target(file_path, context)
                base = os.path.splitext(file_path)[0]
                kept = trash_replaced_targets(
                    [
                        base + pattern
                        for fmt in ("ass", "srt")
                        for pattern in target_sidecar_patterns(target.code, fmt)
                    ],
                    trigger="manual",
                )
                if kept:
                    logger.warning("Batch re-translate: %s stays: %s", kept[0][0], kept[0][1])
                    processed += 1
                    failed += 1
                    continue

                try:
                    result = translate_file(
                        file_path,
                        force=True,
                        arr_context=context or None,
                        target_language=target.code,
                        target_language_name=target.name,
                    )
                    processed += 1
                    if result["success"]:
                        succeeded += 1
                        stats = result.get("stats") or {}
                        output_path = result.get("output_path")
                        # Refresh the original outdated job row so it leaves
                        # the outdated set. translate_file stamps the current
                        # config_hash into result["stats"] on success; without
                        # writing it back to the job, get_outdated_jobs keeps
                        # returning this same job forever and outdated_count
                        # never decrements (bug found 2026-07-08). Mirrors
                        # services.translation_jobs.run_job's update_job call.
                        job_id = job.get("id")
                        if job_id:
                            update_job(job_id, "completed", result=result)
                        # A successful, non-skipped translation must be
                        # flagged the same way every other translate-
                        # completion site does (retranslate_single,
                        # wanted_search) -- otherwise it produces no History
                        # entry at all (bug found 2026-07-08). No wanted item
                        # is involved here (jobs are independent of
                        # wanted_items), so record the MT row directly
                        # instead of routing through finalize_translation.
                        if output_path and not stats.get("skipped"):
                            from services.mt_provisional import record_mt_output

                            out_fmt = stats.get("format") or (
                                "ass" if output_path.endswith(".ass") else "srt"
                            )
                            record_mt_output(file_path, output_path, target.code, out_fmt)
                    else:
                        failed += 1
                except Exception as e:
                    processed += 1
                    failed += 1
                    logger.warning("Re-translate batch: error on %s: %s", file_path, e)

                socketio.emit(
                    "retranslation_progress",
                    {
                        "processed": processed,
                        "total": total,
                        "succeeded": succeeded,
                        "failed": failed,
                        "current_file": file_path,
                    },
                )

            emit_event(
                "translation_complete",
                {
                    "count": processed,
                    "succeeded": succeeded,
                    "failed": failed,
                },
            )

    submit_background(_run_retranslate)

    return jsonify(
        {
            "status": "started",
            "total": total,
        }
    ), 202
