"""Video player routes — HLS streaming, screenshots, subtitle conversion."""

import logging
import os
import re

from flask import Blueprint, jsonify, request, send_file

from config import get_settings, map_path
from extensions import limiter
from security_utils import is_safe_path
from services.video_player import (
    convert_subtitle_to_webvtt,
    generate_hls_playlist,
    generate_screenshot,
)

bp = Blueprint("video", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)

# Screenshot generator allocates a frame buffer proportional to width;
# unbounded values can drive multi-GB ffmpeg allocations.
_SCREENSHOT_WIDTH_MAX = 3840


@bp.route("/video/stream", methods=["GET"])
@limiter.limit("10 per minute")
def get_video_stream():
    """Generate HLS playlist for video streaming.
    ---
    get:
      tags:
        - Video
      summary: Get HLS stream
      description: Generates HLS playlist and segments for browser-based video playback.
      security:
        - apiKeyAuth: []
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
        - in: query
          name: format
          schema:
            type: string
            default: hls
        - in: query
          name: quality
          schema:
            type: string
            default: medium
      responses:
        200:
          description: HLS playlist
          content:
            application/vnd.apple.mpegurl:
              schema:
                type: string
        400:
          description: Invalid request
        404:
          description: File not found
        500:
          description: Processing error
    """
    file_path = request.args.get("file_path")
    if not file_path:
        return jsonify({"error": "file_path parameter is required"}), 400

    # The configured path mapping (#61 A26: a "media_path_mapping" setting
    # that does not exist was read here, so remote paths were never mapped).
    settings = get_settings()
    mapped_path = map_path(file_path)

    if not is_safe_path(mapped_path, settings.media_path):
        return jsonify({"error": "Access denied"}), 403

    if not os.path.exists(mapped_path):
        return jsonify({"error": "File not found"}), 404

    try:
        quality = request.args.get("quality", "medium")
        cache_dir = os.path.join(getattr(settings, "config_dir", "/config"), "cache", "video")
        os.makedirs(cache_dir, exist_ok=True)

        # Generate HLS playlist
        result = generate_hls_playlist(mapped_path, cache_dir, quality=quality)

        # Return playlist file
        if os.path.exists(result["playlist_path"]):
            return send_file(
                result["playlist_path"],
                mimetype="application/vnd.apple.mpegurl",
            )

        return jsonify({"error": "Playlist generation failed"}), 500
    except RuntimeError as e:
        logger.exception("HLS generation failed: %s", e)
        return jsonify({"error": "Internal server error"}), 500
    except Exception:
        logger.exception("Unexpected error generating HLS stream")
        return jsonify({"error": "Internal server error"}), 500


@bp.route("/video/segment", methods=["GET"])
@limiter.exempt
def get_video_segment():
    """Get HLS segment file.
    ---
    get:
      tags:
        - Video
      summary: Get HLS segment
      description: Returns a specific HLS segment file.
      security:
        - apiKeyAuth: []
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
        - in: query
          name: segment
          required: true
          schema:
            type: string
      responses:
        200:
          description: Segment file
          content:
            video/mp2t:
              schema:
                type: string
        400:
          description: Invalid request
        404:
          description: Segment not found
    """
    file_path = request.args.get("file_path")
    segment = request.args.get("segment")

    if not file_path or not segment:
        return jsonify({"error": "file_path and segment are required"}), 400

    # Defence-in-depth: even though is_safe_path catches a realpath escape,
    # reject path separators in the bare segment name so we never have to
    # reason about edge cases (e.g. NTFS reparse points, alternate streams).
    if "/" in segment or "\\" in segment or segment.startswith("."):
        return jsonify({"error": "Invalid segment name"}), 400

    try:
        settings = get_settings()
        cache_dir = os.path.join(getattr(settings, "config_dir", "/config"), "cache", "video")
        segment_path = os.path.join(cache_dir, segment)

        if not is_safe_path(segment_path, cache_dir):
            return jsonify({"error": "Invalid segment path"}), 400

        if os.path.exists(segment_path):
            return send_file(segment_path, mimetype="video/mp2t")
        return jsonify({"error": "Segment not found"}), 404
    except Exception:
        logger.exception("Error serving segment")
        return jsonify({"error": "Internal server error"}), 500


@bp.route("/video/screenshot", methods=["POST"])
@limiter.limit("10 per minute")
def create_screenshot():
    """Generate screenshot from video.
    ---
    post:
      tags:
        - Video
      summary: Generate screenshot
      description: Generates a screenshot from video at specified timestamp.
      security:
        - apiKeyAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                file_path:
                  type: string
                timestamp:
                  type: number
                width:
                  type: integer
      responses:
        200:
          description: Screenshot image
          content:
            image/jpeg:
              schema:
                type: string
        400:
          description: Invalid request
        404:
          description: File not found
        500:
          description: Processing error
    """
    data = request.get_json(silent=True) or {}
    file_path = data.get("file_path")
    timestamp = data.get("timestamp", 0)
    raw_width = data.get("width", 1920)

    if not file_path:
        return jsonify({"error": "file_path is required"}), 400

    try:
        width = max(160, min(int(raw_width), _SCREENSHOT_WIDTH_MAX))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "width must be an integer"}), 400
    try:
        timestamp = max(0.0, float(timestamp))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "timestamp must be a number"}), 400

    # The configured path mapping (#61 A26: a "media_path_mapping" setting
    # that does not exist was read here, so remote paths were never mapped).
    settings = get_settings()
    mapped_path = map_path(file_path)

    if not is_safe_path(mapped_path, settings.media_path):
        return jsonify({"error": "Access denied"}), 403

    if not os.path.exists(mapped_path):
        return jsonify({"error": "File not found"}), 404

    try:
        screenshot_path = generate_screenshot(mapped_path, timestamp, width=width)

        if os.path.exists(screenshot_path):
            return send_file(
                screenshot_path,
                mimetype="image/jpeg",
                as_attachment=False,
            )

        return jsonify({"error": "Screenshot generation failed"}), 500
    except RuntimeError as e:
        logger.exception("Screenshot generation failed: %s", e)
        return jsonify({"error": "Internal server error"}), 500
    except Exception:
        logger.exception("Unexpected error generating screenshot")
        return jsonify({"error": "Internal server error"}), 500


@bp.route("/video/subtitles", methods=["GET"])
@limiter.limit("60 per minute")
def get_subtitle_webvtt():
    """Convert subtitle to WebVTT format.
    ---
    get:
      tags:
        - Video
      summary: Get WebVTT subtitle
      description: Converts subtitle file to WebVTT format for browser playback.
      security:
        - apiKeyAuth: []
      parameters:
        - in: query
          name: file_path
          required: true
          schema:
            type: string
        - in: query
          name: format
          schema:
            type: string
            default: vtt
      responses:
        200:
          description: WebVTT subtitle file
          content:
            text/vtt:
              schema:
                type: string
        400:
          description: Invalid request
        404:
          description: File not found
        500:
          description: Conversion error
    """
    file_path = request.args.get("file_path")
    if not file_path:
        return jsonify({"error": "file_path parameter is required"}), 400

    # The configured path mapping (#61 A26: a "media_path_mapping" setting
    # that does not exist was read here, so remote paths were never mapped).
    settings = get_settings()
    mapped_path = map_path(file_path)

    if not is_safe_path(mapped_path, settings.media_path):
        return jsonify({"error": "Access denied"}), 403

    if not os.path.exists(mapped_path):
        return jsonify({"error": "File not found"}), 404

    # A directory passes both checks above and then reaches ffmpeg, which
    # fails with "Is a directory" and surfaced as HTTP 500 (found 2026-09-03
    # on the deployed rc.5, file_path=/media). Not a way in — the caller has
    # to be inside the library to get here — but a 500 where a 400 belongs.
    if not os.path.isfile(mapped_path):
        return jsonify({"error": "Not a file"}), 400

    try:
        vtt_path = convert_subtitle_to_webvtt(mapped_path)

        if os.path.exists(vtt_path):
            return send_file(
                vtt_path,
                mimetype="text/vtt",
                as_attachment=False,
            )

        return jsonify({"error": "Subtitle conversion failed"}), 500
    except RuntimeError as e:
        logger.exception("Subtitle conversion failed: %s", e)
        return jsonify({"error": "Internal server error"}), 500
    except Exception:
        logger.exception("Unexpected error converting subtitle")
        return jsonify({"error": "Internal server error"}), 500


_TEXT_CODECS = {
    "ass": "ass",
    "ssa": "ass",
    "subrip": "srt",
    "srt": "srt",
    "mov_text": "srt",
    "webvtt": "srt",
    "text": "srt",
    "microdvd": "srt",
}


@bp.route("/video/embedded-subtitle", methods=["GET"])
@limiter.limit("30 per minute")
def get_embedded_subtitle():
    """Text of one embedded subtitle track, for the player.

    The player streams the video itself, so a track inside the container never reaches it.
    This extracts the ``sub_index``-th subtitle stream (the same index ``/tracks`` reports
    as ``sub_index``) as ASS or SRT text, cached per file version. Bitmap tracks (PGS, DVD)
    are refused with 415: there is no text to show.
    ---
    get:
      tags: [Video]
      summary: Embedded subtitle track as text
      parameters:
        - {in: query, name: file_path, required: true, schema: {type: string}}
        - {in: query, name: sub_index, required: true, schema: {type: integer}}
      responses:
        200: {description: Subtitle text, header X-Subtitle-Format ass or srt}
        400: {description: Bad request}
        403: {description: Outside the media path}
        404: {description: File or track not found}
        415: {description: Not a text track}
    """
    import hashlib
    import tempfile

    file_path = request.args.get("file_path")
    try:
        sub_index = int(request.args.get("sub_index", ""))
    except ValueError:
        return jsonify({"error": "sub_index must be an integer"}), 400
    if not file_path or sub_index < 0:
        return jsonify({"error": "file_path and sub_index are required"}), 400

    mapped = map_path(file_path)
    if not is_safe_path(mapped, get_settings().media_path):
        return jsonify({"error": "Access denied"}), 403
    if not os.path.isfile(mapped):
        return jsonify({"error": "File not found"}), 404

    from ass_probe import extract_subtitle_stream, get_media_streams

    try:
        streams = [
            s
            for s in get_media_streams(mapped).get("streams", [])
            if (s.get("codec_type") or "").lower() == "subtitle"
        ]
    except Exception:
        logger.exception("embedded subtitle: probe failed for %s", mapped)
        return jsonify({"error": "Failed to probe video file"}), 500
    if sub_index >= len(streams):
        return jsonify({"error": "Track not found"}), 404
    fmt = _TEXT_CODECS.get((streams[sub_index].get("codec_name") or "").lower())
    if fmt is None:
        return jsonify({"error": "Not a text subtitle track"}), 415

    stat = os.stat(mapped)
    # A cache file name, not a security use of the hash.
    key = hashlib.sha1(
        f"{mapped}|{stat.st_size}|{stat.st_mtime_ns}|{sub_index}".encode(), usedforsecurity=False
    ).hexdigest()
    folder = os.path.join(
        getattr(get_settings(), "config_dir", "") or tempfile.gettempdir(), "cache", "player"
    )
    cached = os.path.join(folder, f"{key}.{fmt}")
    if not os.path.isfile(cached):
        try:
            os.makedirs(folder, exist_ok=True)
            extract_subtitle_stream(mapped, {"sub_index": sub_index, "format": fmt}, cached)
        except Exception:
            logger.exception("embedded subtitle: extraction failed for %s", mapped)
            return jsonify({"error": "Extraction failed"}), 500
    with open(cached, encoding="utf-8", errors="replace") as fh:
        body = fh.read()
    from flask import Response

    return Response(body, mimetype="text/plain", headers={"X-Subtitle-Format": fmt})


@bp.route("/studio/preview", methods=["POST"])
@limiter.limit("15 per minute")
def studio_preview():
    """Render a bounded, seekable scene without persisting user edits."""
    from subprocess import SubprocessError

    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    media, start, audio, body = (selection[k] for k in ("media", "start", "audio", "body"))
    from services.studio_preview import media_duration_ms, preview_slot, scene_clip

    if not preview_slot.acquire(blocking=False):
        return jsonify(error="Preview busy"), 429
    try:
        data = scene_clip(media, start, audio)
        headers = {"Content-Type": "video/webm", "Cache-Control": "private, no-store"}
        if body.get("include_duration") is True:
            duration = media_duration_ms(media)
            if duration:
                headers["X-Studio-Duration-Ms"] = str(duration)
        return data, 200, headers
    except (OSError, SubprocessError, RuntimeError):
        logger.warning("Studio preview failed", exc_info=True)
        return jsonify(error="Unable to render scene"), 422
    finally:
        preview_slot.release()


def _studio_selection():
    from pathlib import Path

    settings = get_settings()
    if not settings.studio_enabled:
        return jsonify(error="Studio disabled"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Expected object"), 400
    source = body.get("path")
    start = body.get("start_ms")
    audio = body.get("audio", 0)
    if (
        not isinstance(source, str)
        or not source
        or "\x00" in source
        or type(start) is not int
        or not 0 <= start <= 86_400_000
        or type(audio) is not int
        or not 0 <= audio < 256
    ):
        return jsonify(error="Invalid selection"), 400
    mapped = os.path.realpath(map_path(source))
    if not is_safe_path(mapped, settings.media_path):
        return jsonify(error="Access denied"), 403
    media = Path(mapped)
    if (
        media.suffix.lower() not in {".mkv", ".mp4", ".m4v", ".webm", ".avi", ".mov"}
        or not media.is_file()
    ):
        return jsonify(error="Unsupported or missing video"), 404

    return dict(media=media, start=start, audio=audio, body=body)


@bp.get("/studio/models")
def studio_models():
    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    from services.studio_models import options

    return jsonify(options())


@bp.get("/studio/ocr-languages")
def studio_ocr_languages():
    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    from services.studio_frame import ocr_languages

    return jsonify(ocr_languages())


def _studio_language(value):
    from whisper.audio import normalize_audio_language

    if isinstance(value, str) and re.fullmatch("[a-zA-Z]{2,3}", value):
        return normalize_audio_language(value)
    return ""


@bp.post("/studio/transcribe")
@limiter.limit("15 per minute")
def studio_transcribe():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services import studio_models as models
    from services.studio_preview import transcribe_selection

    body = selection["body"]
    end = body.get("end_ms")
    start = selection["start"]
    language = _studio_language(body.get("language"))
    name = body.get("backend")
    if (
        type(end) is not int
        or not 100 <= end - start <= 90000
        or end > 86400000
        or not language
        or not (choice := next((x for x in models.options()["speech"] if x["id"] == name), None))
    ):
        return jsonify(error="Invalid selection"), 400
    from services.studio_targets import approved

    if not approved(choice, body):
        return jsonify(error="Confirm destination"), 409
    if choice.get("blocked"):
        return jsonify(error="Insufficient memory"), 409
    if not models.speech_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        timing = {}
        if body.get("word_timestamps") is True and choice.get("word_timestamps") is True:
            timing["word_timestamps"] = True
        from routes.whisper import _get_queue

        with _get_queue().inference_slot(blocking=False) as available:
            if not available:
                return jsonify(error="Whisper busy"), 429
            result = transcribe_selection(
                selection["media"],
                audio_index=selection["audio"],
                language=language,
                start_ms=start,
                end_ms=end,
                backend=models.speech_backend(name, body.get("vad") is not False),
                **timing,
            )
        if not result.success:
            return jsonify(error="Transcription failed"), 422
        duration = None
        if body.get("include_duration") is True:
            from services.studio_preview import media_duration_ms

            duration = media_duration_ms(selection["media"])
        return (
            jsonify(srt=result.srt_content, duration=duration),
            200,
            {"Cache-Control": "no-store"},
        )
    except Exception:
        logger.warning("Studio speech backend failed")
        return jsonify(error="Transcription failed"), 422
    finally:
        models.speech_slot.release()


@bp.get("/studio/glossary")
def studio_glossary():
    from subtitle_tags import valid_tag
    from translator.manager import _load_glossary_entries

    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    target = request.args.get("target", "")
    series_id = request.args.get("series_id", type=int)
    if not valid_tag(target) or not series_id:
        return jsonify(error="Invalid language or series"), 400
    entries = _load_glossary_entries(series_id, target) or []
    return jsonify(terms=[[x["source_term"], x["target_term"]] for x in entries])


@bp.post("/studio/translate")
@limiter.limit("60 per minute")
def studio_translate():
    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    from services import studio_models as models

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid request"), 400
    name = body.get("backend")
    from subtitle_tags import valid_tag

    source, target = body.get("source"), body.get("target")
    lines, before, after = body.get("lines"), body.get("before", []), body.get("after", [])
    entry = next((x for x in models.options()["translation"] if x["id"] == name), None)
    if (
        not entry
        or not valid_tag(source)
        or not valid_tag(target)
        or source.lower() == target.lower()
        or not all(isinstance(x, list) for x in (lines, before, after))
        or not 1 <= len(lines) <= entry["limit"]
        or max(len(before), len(after)) > 2
        or any(
            not isinstance(s, str) or not s.strip() or len(s) > 1500 for s in lines + before + after
        )
    ):
        return jsonify(error="Invalid request"), 400
    terms = body.get("glossary", [])
    if (
        not isinstance(terms, list)
        or len(terms) > 80
        or any(
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(s, str) and 0 < len(s) <= 100 and s.isprintable() for s in pair)
            for pair in terms
        )
    ):
        return jsonify(error="Invalid glossary"), 400
    glossary = [dict(source_term=a, target_term=b) for a, b in terms]
    from services.studio_targets import approved

    if not approved(entry, body):
        return jsonify(error="Confirm destination"), 409
    if not models.translation_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        return (
            jsonify(lines=models.translate(name, lines, source, target, before, after, glossary)),
            200,
            {"Cache-Control": "no-store"},
        )
    except Exception:
        logger.warning("Studio translation backend failed")
        return jsonify(error="Translation failed"), 422
    finally:
        models.translation_slot.release()


@bp.post("/studio/frame")
@limiter.limit("20 per minute")
def studio_frame():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services.studio_frame import frame, sign
    from services.studio_preview import preview_slot

    body = selection["body"]
    script = body.get("script", "")
    if not isinstance(script, str) or len(script) > 250000:
        return jsonify(error="Invalid script"), 400
    if not preview_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        if "box" in body:
            data = sign(
                selection["media"],
                selection["start"],
                body["box"],
                body.get("language", "eng"),
                body.get("end_ms"),
            )
            return jsonify(data), 200, {"Cache-Control": "no-store"}
        return (
            frame(selection["media"], selection["start"], script),
            200,
            {"Content-Type": "image/png", "Cache-Control": "no-store"},
        )
    except Exception:
        return jsonify(error="No reliable result"), 422
    finally:
        preview_slot.release()


@bp.post("/studio/info")
@limiter.limit("30 per minute")
def studio_info():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services.studio_preview import media_duration_ms

    media = selection["media"]
    info = media.stat()
    version = f"{info.st_size}-{info.st_mtime_ns}"
    if selection["body"].get("include_audio") is True:
        from services.studio_preview import media_info

        duration, languages = media_info(media, include_audio=True)
        return jsonify(duration=duration, version=version, audio_languages=languages)
    return jsonify(duration=media_duration_ms(media), version=version)


@bp.post("/studio/export")
@limiter.limit("30 per minute")
def studio_export():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services.studio_export import ChangedError, export

    body = selection["body"]
    media = selection["media"]
    try:
        result = export(media, get_settings().config_dir, body)
    except ChangedError:
        return jsonify(error="Destination changed"), 409
    except (ValueError, TypeError):
        return jsonify(error="Invalid subtitle or selection"), 400
    except Exception:
        logger.warning("Studio export failed")
        return jsonify(error="Unable to write subtitle"), 422
    if body.get("operation") != "inspect":
        try:
            from services.action_log_undo import record_sidecar_change

            path = str(media.with_name(result["name"]))
            record_sidecar_change(
                "edited", path, details={"tool": "studio", "operation": body["operation"]}
            )
            if body["operation"] == "save":
                from db.quality import mark_user_modified

                mark_user_modified(path, source="editor")
        except Exception:
            logger.warning("Unable to record Studio export")
    return jsonify(result)


@bp.post("/studio/font")
@limiter.limit("30 per minute")
def studio_font():
    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    from services.studio_frame import font_coverage

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid input"), 400
    try:
        return jsonify(font_coverage(body.get("family"), body.get("text")))
    except ValueError:
        return jsonify(error="Invalid font or text"), 400
    except Exception:
        return jsonify(error="Font information unavailable"), 422


@bp.post("/studio/sync")
@limiter.limit("4 per minute")
def studio_sync():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services.studio_models import speech_slot
    from services.studio_sync import estimate

    if not speech_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        offset = estimate(
            selection["media"],
            selection["audio"],
            selection["body"].get("rows"),
            getattr(get_settings(), "sync_sanity_threshold_ms", 45000),
        )
        return jsonify(offset_ms=offset)
    except ValueError:
        return jsonify(error="Invalid cue timings"), 400
    except Exception:
        logger.warning("Studio alignment unavailable")
        return jsonify(error="Could not estimate a safe offset"), 422
    finally:
        speech_slot.release()


@bp.post("/studio/timing")
@limiter.limit("12 per minute")
def studio_timing():
    """Preview a timing map or verify one checkpoint using local speech only."""
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services import studio_models, studio_sync
    from services.studio_preview import media_duration_ms

    media, audio, body = (selection[k] for k in ("media", "audio", "body"))
    if not studio_models.speech_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        if "sample" in body:
            from routes.whisper import _get_queue

            with _get_queue().inference_slot(blocking=False) as available:
                if not available:
                    return jsonify(error="Whisper busy"), 429
                result = studio_sync.sample(
                    media, audio, body["sample"], body.get("model"), body.get("language")
                )
        else:
            result = studio_sync.analyze(
                media,
                audio,
                body.get("rows"),
                getattr(get_settings(), "sync_sanity_threshold_ms", 45000),
                mode=body.get("mode", "auto"),
                dialogue=body.get("dialogue"),
            )
            if result["rows"]:
                duration = media_duration_ms(media)
                if duration and max(end for _, end in result["rows"]) > duration + 500:
                    result = {"source": result["source"], "kind": "bounds", "rows": []}
        return jsonify(result), 200, {"Cache-Control": "no-store"}
    except ValueError:
        return jsonify(error="Invalid timing request"), 400
    except Exception:
        logger.warning("Studio timing analysis unavailable", exc_info=True)
        return jsonify(error="Timing analysis unavailable"), 422
    finally:
        studio_models.speech_slot.release()


@bp.post("/studio/exports")
@limiter.limit("60 per minute")
def studio_exports():
    selection = _studio_selection()
    if not isinstance(selection, dict):
        return selection
    from services.studio_export import list_exports

    return jsonify(list_exports(selection["media"]))


@bp.route("/studio/profiles", methods=["GET", "PUT"])
def studio_profiles():
    import json

    from db.config import save_config_entry
    from services import studio_profiles as presets

    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    if request.method == "PUT":
        try:
            data = presets.validate(request.get_json(silent=True))
        except ValueError:
            return jsonify(error="Invalid profiles"), 400
        save_config_entry(presets.KEY, json.dumps(data))
    else:
        data = presets.settings()
    return jsonify(**data, recommended=presets.recommended(), providers=sorted(presets.PROVIDERS))


@bp.post("/studio/review")
@limiter.limit("30 per minute")
def studio_review():
    from services import studio_models as models
    from services import studio_review as review
    from services.studio_targets import approved
    from subtitle_tags import valid_tag

    if not get_settings().studio_enabled:
        return jsonify(error="Studio disabled"), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid input"), 400
    data = {
        key: body.get(key)
        for key in ("source", "target", "sourceLine", "draft", "before", "after", "ui")
    }
    if (
        not all(isinstance(v, str) and len(v) <= 1200 for v in data.values())
        or not all(valid_tag(data[k]) for k in ("source", "target"))
        or not data["sourceLine"].strip()
        or data["ui"] not in ("de", "en")
    ):
        return jsonify(error="Invalid lines"), 400
    entry = next(
        (x for x in models.options()["translation"] if x["id"] == body.get("backend")), None
    )
    if not entry or not review.supported(entry["id"]):
        return jsonify(error="Unavailable model"), 400
    if not approved(entry, body):
        return jsonify(error="Confirm destination"), 409
    if not models.translation_slot.acquire(blocking=False):
        return jsonify(error="Busy"), 429
    try:
        return jsonify(review.review(entry["id"], data))
    except Exception:
        logger.warning("Studio proofreader returned no usable assessment")
        return jsonify(error="Review unavailable"), 422
    finally:
        models.translation_slot.release()
