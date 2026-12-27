"""Sonarr webhook handler — /api/v1/webhook/sonarr."""

from flask import jsonify, request

from extensions import limiter
from routes.webhooks import (
    _log_pathless_download,
    _spawn_pipeline,
    bp,
    logger,
    refresh_library_listing,
    resolve_webhook_instance,
    webhook_authorized,
)


@bp.route("/webhook/sonarr", methods=["POST"])
@limiter.limit("30/minute")
def webhook_sonarr():
    """Handle Sonarr webhook (OnDownload event).
    ---
    post:
      security: []
      tags:
        - Webhooks
      summary: Sonarr webhook endpoint
      description: |
        Receives webhook notifications from Sonarr. Supports Test and Download event types.
        On Download events, triggers the auto-pipeline (delay, scan, search, translate) in a background thread.

        Expected payload structure (Sonarr OnDownload):
        ```json
        {
          "eventType": "Download",
          "series": {"id": 1, "title": "Show Name"},
          "episodeFile": {"path": "/path/to/file.mkv"}
        }
        ```
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                eventType:
                  type: string
                  enum: [Test, Download]
                series:
                  type: object
                  properties:
                    id:
                      type: integer
                    title:
                      type: string
                episodeFile:
                  type: object
                  properties:
                    path:
                      type: string
      responses:
        200:
          description: |
            Test acknowledged, or the event was ignored. A Download event
            carrying no single file path is ignored rather than rejected:
            Sonarr sends one notification per imported file and a second
            one summarising the import operation under `episodeFiles`, and
            only the per-file form has work attached. Neither is a
            malformed request.
        202:
          description: Download pipeline queued
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  file_path:
                    type: string
                  delay_minutes:
                    type: integer
                  auto_pipeline:
                    type: boolean
        400:
          description: file_path resolved outside the configured media_path
    """
    from config import get_settings, map_path
    from security_utils import is_safe_path

    # Auth: the webhook secret, or the API key while legacy auth is on
    _s = get_settings()
    if not webhook_authorized(_s):
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    event_type = data.get("eventType", "")

    if event_type == "Test":
        return jsonify({"status": "ok", "message": "Test received"}), 200

    refresh_library_listing("series", data, request.args.get("instance"))

    if event_type != "Download":
        return jsonify({"status": "ignored", "event": event_type}), 200

    episode_file = data.get("episodeFile", {})
    file_path = episode_file.get("path", "")
    series = data.get("series", {})

    if not file_path:
        # Not a malformed request. Sonarr v4.0.19 sends two notifications per
        # import, both with eventType "Download": one per file with
        # `episodeFile`, and one for the operation with `episodeFiles` (plural)
        # — and only the singular one is read here. Answering 4xx to the other
        # made Sonarr record the notification as broken and fill its log with
        # stack traces that meant nothing, which is how a real webhook failure
        # would have gone unnoticed.
        #
        # Not dropped silently: that 400 storm was the only visible sign the
        # import path was dead, and downgrading the status must not downgrade
        # the visibility. `_log_pathless_download` decides how loud to be — it
        # recognises the import-summary companion (which is routine and
        # harmless) and keeps a warning for anything it does not know.
        _log_pathless_download("Sonarr", event_type, data)
        return jsonify({"status": "ignored", "reason": "No file path in webhook payload"}), 200

    file_path = map_path(file_path)
    if not is_safe_path(file_path, _s.media_path):
        return jsonify({"error": "file_path outside configured media_path"}), 400

    title = f"{series.get('title', 'Unknown')} — {file_path}"
    series_id = series.get("id")

    logger.info("Sonarr webhook: %s", title)

    instance, instance_error = resolve_webhook_instance(
        "series", data, request.args.get("instance")
    )
    if instance_error:
        return jsonify({"error": instance_error}), 400
    if data.get("isUpgrade") and _s.upgrade_quarantine_sidecars:
        # The video was replaced: what Sublarr saved for the old one no longer fits.
        from services.upgrade_sidecars import quarantine_for_upgrade

        quarantine_for_upgrade(file_path)

    _spawn_pipeline(file_path, title, series_id=series_id, instance_name=instance)

    s = get_settings()
    return jsonify(
        {
            "status": "queued",
            "file_path": file_path,
            "delay_minutes": s.webhook_delay_minutes,
            "auto_pipeline": bool(
                s.webhook_auto_scan or s.webhook_auto_search or s.webhook_auto_translate
            ),
        }
    ), 202
