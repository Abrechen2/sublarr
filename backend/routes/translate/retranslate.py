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
    from ollama_model_setting import effective_ollama_model

    s = get_settings()
    current_hash = s.get_translation_config_hash()
    outdated = get_outdated_jobs_count(current_hash)

    return jsonify(
        {
            "current_hash": current_hash,
            "outdated_count": outdated,
            "ollama_model": effective_ollama_model(),
            "target_language": s.target_language,
        }
    )


@bp.route("/retranslate/<int:job_id>", methods=["POST"])
def retranslate_single(job_id):
    """Re-translate a single item, restoring the old subtitle if translation fails.
    ---
    post:
      tags:
        - Translate
      summary: Re-translate single item
      description: Replaces the existing subtitle on success. Accepts job ID or wanted item ID.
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
    from db.jobs import get_job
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
    from services.retranslation import start_retranslation
    from services.retranslation_targets import TargetConflictError
    from translator.target_resolution import resolve_translation_target

    if wanted_item and wanted_item.get("target_language"):
        target_code = wanted_item["target_language"]
    else:
        target_code = resolve_translation_target(file_path, (job or {}).get("arr_context")).code

    context = dict((job or {}).get("arr_context") or {})
    if wanted_item:
        from wanted_search.process import _build_arr_context

        context.update(_build_arr_context(wanted_item))
    try:
        new_id = start_retranslation(
            file_path, target_code, context, wanted_item, run=_run_job, submit=submit_background
        )
    except TargetConflictError as exc:
        logger.warning("Cannot stage retranslation: %s", exc)
        return jsonify(
            {
                "error": "The existing translation could not be moved to the trash.",
                "paths": [exc.path],
            }
        ), 409
    if not new_id:
        return jsonify({"error": "Could not start retranslation"}), 503

    return jsonify({"status": "started", "job_id": new_id, "file_path": file_path}), 202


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
    from services.retranslation_targets import RetranslationTargets
    from translator import translate_file
    from translator.target_resolution import resolve_translation_target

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
                processed += 1
                try:
                    if (
                        wanted_item_path_refusal({**context, "file_path": file_path})
                        or not is_safe_path(file_path, s.media_path)
                        or not os.path.isfile(file_path)
                    ):
                        failed += 1
                        continue

                    # Keep aliases of this profile's language recoverable (#254).
                    target = resolve_translation_target(file_path, context)
                    targets = RetranslationTargets(file_path, target.code)
                    targets.stage()
                    result = None
                    try:
                        with targets.guard():
                            result = translate_file(
                                file_path,
                                force=True,
                                arr_context=context or None,
                                target_language=target.code,
                                target_language_name=target.name,
                                source_language=target.source,
                            )
                    finally:
                        installed = targets.finish(result)
                    if installed:
                        stats = result.get("stats") or {}
                        output_path = result["output_path"]
                        # Only a verified output resolves an outdated job and
                        # qualifies for machine-translation provenance.
                        if job.get("id"):
                            update_job(job["id"], "completed", result=result)
                        from services.mt_provisional import record_mt_output

                        out_fmt = stats.get("format") or (
                            "ass" if output_path.lower().endswith(".ass") else "srt"
                        )
                        record_mt_output(file_path, output_path, target.code, out_fmt)
                        succeeded += 1
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    logger.warning("Re-translate batch: error on %s: %s", file_path, e)
                finally:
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
