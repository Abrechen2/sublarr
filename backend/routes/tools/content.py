"""Subtitle content routes: preview, content GET/PUT, backup."""

import logging
import os

from flask import jsonify, request

from error_utils import internal_error_response
from routes.tools import bp
from routes.tools._helpers import _create_backup, _validate_file_path
from services.action_log_undo import record_sidecar_change

logger = logging.getLogger(__name__)


# -- Preview --------------------------------------------------------------------


@bp.route("/preview", methods=["GET"])
def preview_file():
    """Preview the first 100 lines of a subtitle file.
    ---
    get:
      security:
        - apiKeyAuth: []
      tags:
        - Tools
      summary: Preview subtitle file
      description: Returns the first 100 lines of a subtitle file with encoding detection.
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
          description: Path to subtitle file (must be under media_path)
      responses:
        200:
          description: File preview
          content:
            application/json:
              schema:
                type: object
                properties:
                  format:
                    type: string
                    enum: [ass, srt]
                  lines:
                    type: array
                    items:
                      type: string
                  total_lines:
                    type: integer
                  encoding:
                    type: string
        400:
          description: Invalid file path or unsupported format
        403:
          description: File outside media_path
        404:
          description: File not found
        500:
          description: Processing error
    """
    file_path = request.args.get("file_path", "")

    error, result = _validate_file_path(file_path)
    if error:
        return jsonify({"error": error}), result

    abs_path = result

    try:
        from subtitle_encoding import read_subtitle_text

        decoded = read_subtitle_text(abs_path)
        detected_encoding = decoded.encoding
        all_lines = decoded.text.splitlines()

        total_lines = len(all_lines)
        preview_lines = [line.rstrip("\n\r") for line in all_lines[:100]]

        ext = os.path.splitext(abs_path)[1].lower()
        fmt = "ass" if ext in (".ass", ".ssa") else "srt"

        return jsonify(
            {
                "format": fmt,
                "lines": preview_lines,
                "total_lines": total_lines,
                "encoding": detected_encoding,
            }
        )

    except Exception as exc:
        logger.error("Preview failed for %s: %s", abs_path, exc)
        return internal_error_response("Preview failed")


# -- Content (Full Read/Write for Editor) --------------------------------------


@bp.route("/content", methods=["GET"])
def get_file_content():
    """Read full subtitle file content for editing.
    ---
    get:
      security:
        - apiKeyAuth: []
      tags:
        - Tools
      summary: Read full subtitle content
      description: Returns the complete content of a subtitle file with encoding detection and metadata. Used by the subtitle editor for full file loading.
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
          description: Path to subtitle file (must be under media_path)
      responses:
        200:
          description: Full file content
          content:
            application/json:
              schema:
                type: object
                properties:
                  format:
                    type: string
                    enum: [ass, srt]
                  content:
                    type: string
                  encoding:
                    type: string
                  size_bytes:
                    type: integer
                  total_lines:
                    type: integer
                  last_modified:
                    type: number
                    description: File modification time (for optimistic concurrency)
        400:
          description: Invalid file path or unsupported format
        403:
          description: File outside media_path
        404:
          description: File not found
        500:
          description: Processing error
    """
    file_path = request.args.get("file_path", "")

    error, result = _validate_file_path(file_path)
    if error:
        return jsonify({"error": error}), result

    abs_path = result

    try:
        from subtitle_encoding import read_subtitle_text

        content, detected_encoding, _basis = read_subtitle_text(abs_path)

        ext = os.path.splitext(abs_path)[1].lower()
        fmt = "ass" if ext in (".ass", ".ssa") else "srt"

        return jsonify(
            {
                "format": fmt,
                "content": content,
                "encoding": detected_encoding,
                "size_bytes": os.path.getsize(abs_path),
                "total_lines": len(content.splitlines()),
                "last_modified": os.path.getmtime(abs_path),
            }
        )

    except Exception as exc:
        logger.error("Content read failed for %s: %s", abs_path, exc)
        return internal_error_response("Content read failed")


@bp.route("/content", methods=["PUT"])
def save_file_content():
    """Save edited subtitle content with optimistic concurrency check.
    ---
    put:
      security:
        - apiKeyAuth: []
      tags:
        - Tools
      summary: Save edited subtitle content
      description: Saves edited subtitle content after creating a .bak backup. Checks last_modified for optimistic concurrency -- returns 409 if the file was modified since it was loaded.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required:
                - file_path
                - content
                - last_modified
              properties:
                file_path:
                  type: string
                  description: Path to subtitle file (must be under media_path)
                content:
                  type: string
                  description: Full edited file content
                last_modified:
                  type: number
                  description: last_modified value from GET /content response
      responses:
        200:
          description: File saved successfully
          content:
            application/json:
              schema:
                type: object
                properties:
                  status:
                    type: string
                  backup_path:
                    type: string
                  new_mtime:
                    type: number
        400:
          description: Invalid parameters
        403:
          description: File outside media_path
        404:
          description: File not found
        409:
          description: File modified since loaded (optimistic concurrency conflict)
        500:
          description: Save error
    """
    data = request.get_json() or {}
    file_path = data.get("file_path", "")
    content = data.get("content")
    last_modified = data.get("last_modified")

    if content is None:
        return jsonify({"error": "content is required"}), 400
    if last_modified is None:
        return jsonify({"error": "last_modified is required"}), 400

    error, result = _validate_file_path(file_path)
    if error:
        return jsonify({"error": error}), result

    abs_path = result

    try:
        # Optimistic concurrency: check if file was modified since loaded
        current_mtime = os.path.getmtime(abs_path)
        if abs(current_mtime - float(last_modified)) > 0.01:
            return jsonify(
                {
                    "error": "File has been modified since you loaded it",
                    "current_mtime": current_mtime,
                }
            ), 409

        # Create backup BEFORE writing (mandatory -- project safety rule)
        bak_path = _create_backup(abs_path)

        # Write content as UTF-8
        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(content)

        new_mtime = os.path.getmtime(abs_path)

        # Trust guard: a manual save marks the file as hand-edited so the
        # upgrade automation won't silently replace it later. Non-fatal —
        # the save itself already succeeded.
        try:
            from db.quality import mark_user_modified

            mark_user_modified(abs_path, source="editor")
        except Exception as mark_err:  # noqa: BLE001 — never fail a completed save
            logger.warning("Could not record user-modified marker for %s: %s", abs_path, mark_err)

        logger.info("Content saved: %s (backup: %s)", abs_path, bak_path)
        record_sidecar_change("edited", abs_path, bak_path, details={"tool": "editor"})

        return jsonify(
            {
                "status": "saved",
                "backup_path": bak_path,
                "new_mtime": new_mtime,
            }
        )

    except Exception as exc:
        logger.error("Content save failed for %s: %s", abs_path, exc)
        return internal_error_response("Content save failed")


# -- Backup Content (for Diff View) --------------------------------------------


@bp.route("/backup", methods=["GET"])
def get_backup_content():
    """Read backup file content for diff comparison.
    ---
    get:
      security:
        - apiKeyAuth: []
      tags:
        - Tools
      summary: Read backup file content
      description: Returns the content of the .bak backup file for the given original file path. Used for diff view in the subtitle editor.
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
          description: Path to the ORIGINAL subtitle file (not the .bak path)
      responses:
        200:
          description: Backup content
          content:
            application/json:
              schema:
                type: object
                properties:
                  content:
                    type: string
                  encoding:
                    type: string
                  backup_path:
                    type: string
        400:
          description: Invalid file path or unsupported format
        403:
          description: File outside media_path
        404:
          description: Original file or backup not found
        500:
          description: Read error
    """
    file_path = request.args.get("file_path", "")

    error, result = _validate_file_path(file_path)
    if error:
        return jsonify({"error": error}), result

    abs_path = result

    try:
        # Same lookup as _create_backup: hidden folder first, legacy sibling second.
        from subtitle_filename import find_existing_bak

        bak_path = find_existing_bak(abs_path)

        if not bak_path:
            return jsonify({"error": f"No backup found for {file_path}"}), 404

        from subtitle_encoding import read_subtitle_text

        content, detected_encoding, _basis = read_subtitle_text(bak_path)

        return jsonify(
            {
                "content": content,
                "encoding": detected_encoding,
                "backup_path": bak_path,
            }
        )

    except Exception as exc:
        logger.error("Backup read failed for %s: %s", abs_path, exc)
        return internal_error_response("Backup read failed")
