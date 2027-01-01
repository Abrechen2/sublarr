"""Advanced sync route: /advanced-sync."""

import logging

from flask import jsonify, request

from error_utils import internal_error_response
from line_loss import describe, refusal, retime_events
from routes.tools import bp
from routes.tools._helpers import _create_backup, _save_over_backup, _validate_file_path
from services.action_log_undo import record_sidecar_change
from subtitle_encoding import load_subtitle_file

logger = logging.getLogger(__name__)


def _sync_preview(subs, change, operation, *, events=None, **params):
    """Preview of a sync operation on up to 5 representative events (default: all lines).

    Returns before/after timestamps for first, 25%, 50%, 75%, last events, and
    the lines the operation would lose.
    """
    if events is None:
        events = [e for e in subs.events if not e.is_comment]
    n = len(events)
    indices = sorted({0, n // 4, n // 2, 3 * n // 4, n - 1}) if n else []
    before = [(events[i].start, events[i].end) for i in indices]

    lost = retime_events(subs, change)

    return jsonify(
        {
            "status": "preview",
            "operation": operation,
            "events": [
                {
                    "index": i,
                    "text": events[i].plaintext[:60],
                    "before": {"start": start, "end": end},
                    "after": {"start": events[i].start, "end": events[i].end},
                }
                for i, (start, end) in zip(indices, before, strict=True)
            ],
            **describe(lost),
            **params,
        }
    )


# -- Advanced Sync --------------------------------------------------------------


@bp.route("/advanced-sync", methods=["POST"])
def advanced_sync():
    """Apply advanced sync operations (offset, speed, framerate) via pysubs2.
    ---
    post:
      security:
        - apiKeyAuth: []
      tags:
        - Tools
      summary: Advanced subtitle sync
      description: Applies advanced timing sync operations to a subtitle file using pysubs2. Supports offset (ms shift), speed (playback rate adjustment), and framerate conversion. Creates a .bak backup before modifying. Supports preview mode.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required:
                - file_path
                - operation
              properties:
                file_path:
                  type: string
                  description: Path to subtitle file (must be under media_path)
                operation:
                  type: string
                  enum: [offset, speed, framerate]
                  description: Sync operation type
                offset_ms:
                  type: integer
                  description: Offset in milliseconds (for operation=offset)
                speed_factor:
                  type: number
                  description: Speed multiplier 0.5-2.0 (for operation=speed)
                in_fps:
                  type: number
                  description: Source framerate (for operation=framerate)
                out_fps:
                  type: number
                  description: Target framerate (for operation=framerate)
                preview:
                  type: boolean
                  description: If true, return preview of changes without saving
                  default: false
      responses:
        200:
          description: Sync applied or preview returned
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  operation:
                    type: string
                  events:
                    type: integer
        400:
          description: Invalid parameters
        403:
          description: File outside media_path
        404:
          description: File not found
        422:
          description: Lines would end before the start of the video and be lost (lost_count, lost_lines); nothing was changed
        500:
          description: Processing error
    """

    data = request.get_json() or {}
    file_path = data.get("file_path", "")
    operation = data.get("operation", "")
    preview = data.get("preview", False)
    chapter_range = data.get("chapter_range")

    if operation not in ("offset", "speed", "framerate"):
        return jsonify({"error": "operation must be one of: offset, speed, framerate"}), 400

    error, result = _validate_file_path(file_path)
    if error:
        return jsonify({"error": error}), result

    abs_path = result

    try:
        subs = load_subtitle_file(abs_path)
        event_count = len([e for e in subs.events if not e.is_comment])

        if operation == "offset":
            offset_ms = data.get("offset_ms")
            if offset_ms is None or not isinstance(offset_ms, (int, float)):
                return jsonify(
                    {"error": "offset_ms (integer) is required for offset operation"}
                ), 400
            offset_ms = int(offset_ms)

            if chapter_range:
                cr_start = chapter_range.get("start_ms")
                cr_end = chapter_range.get("end_ms")
                if not isinstance(cr_start, (int, float)) or not isinstance(cr_end, (int, float)):
                    return jsonify(
                        {"error": "chapter_range must have start_ms and end_ms integers"}
                    ), 400
                cr_start = int(cr_start)
                cr_end = int(cr_end)

                in_range = [
                    e for e in subs.events if not e.is_comment and cr_start <= e.start < cr_end
                ]

                def shift_range():
                    for event in in_range:
                        event.start += offset_ms
                        event.end += offset_ms

                if preview:
                    return _sync_preview(
                        subs,
                        shift_range,
                        operation,
                        events=in_range,
                        offset_ms=offset_ms,
                        chapter_range={"start_ms": cr_start, "end_ms": cr_end},
                    )

                lost = retime_events(subs, shift_range)
                if lost:
                    return jsonify(refusal(lost)), 422
                bak_path = _create_backup(abs_path)
                _save_over_backup(subs, abs_path, bak_path)
                logger.info(
                    "Chapter-range offset %dms [%d-%d ms] applied to %s (%d events)",
                    offset_ms,
                    cr_start,
                    cr_end,
                    abs_path,
                    len(in_range),
                )
                record_sidecar_change(
                    "timing_adjusted",
                    abs_path,
                    bak_path,
                    summary_key="timing_shifted",
                    params={"offset_ms": offset_ms, "count": len(in_range)},
                    details={"tool": "advanced-sync", "chapter_range": [cr_start, cr_end]},
                )
                return jsonify(
                    {
                        "status": "synced",
                        "operation": "offset",
                        "events": len(in_range),
                        "offset_ms": offset_ms,
                        "chapter_range": {"start_ms": cr_start, "end_ms": cr_end},
                    }
                )

            def shift_all():
                subs.shift(ms=offset_ms)

            if preview:
                return _sync_preview(subs, shift_all, operation, offset_ms=offset_ms)

            lost = retime_events(subs, shift_all)
            if lost:
                return jsonify(refusal(lost)), 422
            bak_path = _create_backup(abs_path)
            _save_over_backup(subs, abs_path, bak_path)
            record_sidecar_change(
                "timing_adjusted",
                abs_path,
                bak_path,
                summary_key="timing_shifted",
                params={"offset_ms": offset_ms, "count": event_count},
                details={"tool": "advanced-sync"},
            )

            logger.info("Advanced sync (offset %dms) applied to %s", offset_ms, abs_path)
            return jsonify(
                {
                    "status": "synced",
                    "operation": "offset",
                    "events": event_count,
                    "offset_ms": offset_ms,
                }
            )

        elif operation == "speed":
            speed_factor = data.get("speed_factor")
            if speed_factor is None or not isinstance(speed_factor, (int, float)):
                return jsonify(
                    {"error": "speed_factor (float) is required for speed operation"}
                ), 400
            speed_factor = float(speed_factor)
            if not (0.5 <= speed_factor <= 2.0):
                return jsonify({"error": "speed_factor must be between 0.5 and 2.0"}), 400

            def apply_speed():
                for event in subs.events:
                    event.start = round(event.start / speed_factor)
                    event.end = round(event.end / speed_factor)

            if preview:
                return _sync_preview(subs, apply_speed, operation, speed_factor=speed_factor)

            lost = retime_events(subs, apply_speed)
            if lost:
                return jsonify(refusal(lost)), 422
            bak_path = _create_backup(abs_path)
            _save_over_backup(subs, abs_path, bak_path)
            record_sidecar_change(
                "timing_adjusted",
                abs_path,
                bak_path,
                params={"speed_factor": speed_factor},
                details={"tool": "advanced-sync", "operation": "speed"},
            )

            logger.info("Advanced sync (speed %.2fx) applied to %s", speed_factor, abs_path)
            return jsonify(
                {
                    "status": "synced",
                    "operation": "speed",
                    "events": event_count,
                    "speed_factor": speed_factor,
                }
            )

        elif operation == "framerate":
            in_fps = data.get("in_fps")
            out_fps = data.get("out_fps")
            if in_fps is None or out_fps is None:
                return jsonify(
                    {"error": "in_fps and out_fps are required for framerate operation"}
                ), 400
            in_fps = float(in_fps)
            out_fps = float(out_fps)
            if in_fps <= 0 or out_fps <= 0:
                return jsonify({"error": "in_fps and out_fps must be positive"}), 400

            def convert_framerate():
                subs.transform_framerate(in_fps, out_fps)

            if preview:
                return _sync_preview(
                    subs,
                    convert_framerate,
                    operation,
                    in_fps=in_fps,
                    out_fps=out_fps,
                )

            lost = retime_events(subs, convert_framerate)
            if lost:
                return jsonify(refusal(lost)), 422
            bak_path = _create_backup(abs_path)
            _save_over_backup(subs, abs_path, bak_path)
            record_sidecar_change(
                "timing_adjusted",
                abs_path,
                bak_path,
                params={"in_fps": in_fps, "out_fps": out_fps},
                details={"tool": "advanced-sync", "operation": "framerate"},
            )

            logger.info(
                "Advanced sync (framerate %.3f->%.3f) applied to %s", in_fps, out_fps, abs_path
            )
            return jsonify(
                {
                    "status": "synced",
                    "operation": "framerate",
                    "events": event_count,
                    "in_fps": in_fps,
                    "out_fps": out_fps,
                }
            )

    except Exception as exc:
        logger.error("Advanced sync failed for %s: %s", abs_path, exc)
        return internal_error_response("Advanced sync failed")
