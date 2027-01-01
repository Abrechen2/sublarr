"""Library series management routes — per-series settings + glossary suggestions."""

import logging

from flask import jsonify, request

from routes._instance import SERIES, request_instance
from routes.library import bp

logger = logging.getLogger(__name__)


@bp.route("/library/series/<int(signed=True):series_id>/settings", methods=["PUT"])
def update_series_settings(series_id):
    """Update per-series settings (e.g. absolute_order flag).
    ---
    put:
      tags:
        - Library
      summary: Update series settings
      description: Updates per-series configuration flags. Currently supports the absolute_order flag for AniDB absolute episode ordering.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: series_id
          required: true
          schema:
            type: integer
          description: Sonarr series ID
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                absolute_order:
                  type: boolean
                  description: When true, use AniDB absolute episode numbers for provider searches
      responses:
        200:
          description: Settings updated
          content:
            application/json:
              schema:
                type: object
                properties:
                  success:
                    type: boolean
                  series_id:
                    type: integer
                  absolute_order:
                    type: boolean
        400:
          description: Invalid request body
    """
    from db.repositories.anidb import AnidbRepository

    body = request.get_json(force=True, silent=True) or {}
    if "absolute_order" not in body:
        return jsonify({"success": False, "error": "absolute_order field required"}), 400

    from services.media_ids import series_owner_key

    enabled = bool(body["absolute_order"])
    # Standalone series: stored under the owner key (negated id).
    AnidbRepository().set_absolute_order(
        series_owner_key(series_id), enabled, request_instance(SERIES)
    )
    logger.debug("Series %d: absolute_order set to %s", series_id, enabled)
    return jsonify({"success": True, "series_id": series_id, "absolute_order": enabled})


@bp.route("/series/<int(signed=True):series_id>/glossary/suggest", methods=["POST"])
def suggest_glossary_candidates(series_id):
    """Extract glossary term candidates from subtitle sidecars for a series.
    ---
    post:
      tags:
        - Library
      summary: Suggest glossary candidates
      description: >
        Scans the series subtitle sidecar files and returns frequency-based
        proper-noun candidates suitable for seeding the glossary. Does not
        write anything to the database.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: series_id
          required: true
          schema:
            type: integer
          description: Sonarr series ID
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                source_lang:
                  type: string
                  default: en
                  description: Language tag used in sidecar filenames (e.g. "en")
                min_freq:
                  type: integer
                  default: 3
                  description: Minimum occurrence count to include a candidate
      responses:
        200:
          description: Candidate terms (empty list when series not found or no subs)
          content:
            application/json:
              schema:
                type: object
                properties:
                  candidates:
                    type: array
                    items:
                      type: object
                  series_id:
                    type: integer
                  message:
                    type: string
                    nullable: true
    """
    import routes.library as _lib_pkg
    from arr_errors import outages_raise
    from config import map_path
    from services.media_ids import resolve_series_ref
    from sonarr_client import get_sonarr_client

    ref = resolve_series_ref(series_id)
    path_filter = None
    if not ref.is_standalone:
        with outages_raise():
            series = get_sonarr_client(request_instance(SERIES)).get_series_by_id(series_id)
        media_path = map_path(series["path"]) if series and series.get("path") else ""
    else:
        # Standalone: the series folder from the standalone scan.
        from db.standalone import get_standalone_series
        from services.standalone_library import series_folder_allowed, standalone_path_allowed

        series = get_standalone_series(ref.id)
        media_path = (series or {}).get("folder_path") or ""
        if media_path and not series_folder_allowed(media_path):
            # Never read subtitles behind a folder that leads out of the media folder.
            media_path = ""
        folder = media_path
        path_filter = lambda fp: standalone_path_allowed(fp, folder)  # noqa: E731
    if not media_path:
        return jsonify(
            {"candidates": [], "series_id": series_id, "message": "Series media path not found"}
        )

    body = request.get_json(silent=True) or {}
    source_lang = (body.get("source_lang") or "en").strip()
    try:
        min_freq = int(body.get("min_freq") or 3)
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "min_freq must be an integer"}), 400

    candidates = _lib_pkg.extract_candidates(
        media_path,
        source_lang=source_lang,
        min_freq=min_freq,
        max_candidates=100,
        **({"path_filter": path_filter} if path_filter else {}),
    )

    return jsonify({"candidates": candidates, "series_id": series_id})
