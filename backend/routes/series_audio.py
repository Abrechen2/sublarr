"""Series audio track preference endpoints.

GET  /api/v1/series/<series_id>/audio-track-pref
PUT  /api/v1/series/<series_id>/audio-track-pref
"""

import logging

from flask import Blueprint, jsonify, request

from db.repositories.series_audio import SeriesAudioRepository
from routes._instance import SERIES, request_instance
from services.media_ids import owner_key_url_values

bp = Blueprint("series_audio", __name__, url_prefix="/api/v1/series")

# Standalone titles are stored under their owner key (negated id), see
# docs/specs/standalone-ids.md; the view functions receive that key.
bp.url_value_preprocessor(owner_key_url_values)

logger = logging.getLogger(__name__)


@bp.route("/<int(signed=True):series_id>/audio-track-pref", methods=["GET"])
def get_audio_track_pref(series_id: int):
    """Return the pinned audio track index for a series.

    Returns {"series_id": int, "preferred_audio_track_index": int | null}.
    Returns null when no preference is set (auto-select will be used).
    """
    pref = SeriesAudioRepository().get_audio_track_pref(series_id, request_instance(SERIES))
    return jsonify({"series_id": series_id, "preferred_audio_track_index": pref})


@bp.route("/<int(signed=True):series_id>/audio-track-pref", methods=["PUT"])
def set_audio_track_pref(series_id: int):
    """Set or clear the pinned audio track index for a series.

    Body: {"preferred_audio_track_index": int | null}
    Pass null to clear the preference (auto-select resumes).
    """
    data = request.get_json(force=True, silent=True) or {}
    raw = data.get("preferred_audio_track_index", "MISSING")

    if raw == "MISSING":
        return jsonify({"error": "preferred_audio_track_index is required"}), 400

    if raw is not None and (not isinstance(raw, int) or raw < 0):
        return (
            jsonify(
                {"error": "preferred_audio_track_index must be a non-negative integer or null"}
            ),
            400,
        )

    SeriesAudioRepository().set_audio_track_pref(
        series_id=series_id, track_index=raw, instance_name=request_instance(SERIES)
    )
    logger.info("Series %d: preferred_audio_track_index -> %s", series_id, raw)
    return jsonify({"series_id": series_id, "preferred_audio_track_index": raw})
