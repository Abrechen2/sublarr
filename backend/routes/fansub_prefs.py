"""Fansub preference rules per series.

GET  /api/v1/series/<id>/fansub-prefs  — read prefs (defaults if unset)
PUT  /api/v1/series/<id>/fansub-prefs  — upsert prefs
DELETE /api/v1/series/<id>/fansub-prefs — clear prefs
"""

from flask import Blueprint, jsonify, request

from db.repositories.fansub_prefs import FansubPreferenceRepository
from routes._instance import SERIES, request_instance
from services.media_ids import owner_key_url_values

bp = Blueprint("fansub_prefs", __name__, url_prefix="/api/v1/series")

# Standalone titles are stored under their owner key (negated id), see
# docs/specs/standalone-ids.md; the view functions receive that key.
bp.url_value_preprocessor(owner_key_url_values)


_DEFAULTS = {"preferred_groups": [], "excluded_groups": [], "bonus": 20}


@bp.route("/<int(signed=True):series_id>/fansub-prefs", methods=["GET"])
def get_fansub_prefs(series_id: int):
    """Return fansub preferences for a series (defaults if not configured)."""
    prefs = FansubPreferenceRepository().get_fansub_prefs(series_id, request_instance(SERIES))
    if prefs is None:
        return jsonify({"series_id": series_id, **_DEFAULTS})
    return jsonify(prefs)


@bp.route("/<int(signed=True):series_id>/fansub-prefs", methods=["PUT"])
def set_fansub_prefs(series_id: int):
    """Upsert fansub preferences for a series."""
    data = request.get_json(force=True, silent=True) or {}

    preferred = data.get("preferred_groups", [])
    excluded = data.get("excluded_groups", [])
    bonus = data.get("bonus", 20)

    if not isinstance(preferred, list) or not all(isinstance(g, str) for g in preferred):
        return jsonify({"error": "preferred_groups must be a list of strings"}), 400
    if not isinstance(excluded, list) or not all(isinstance(g, str) for g in excluded):
        return jsonify({"error": "excluded_groups must be a list of strings"}), 400
    if not isinstance(bonus, int):
        return jsonify({"error": "bonus must be an integer"}), 400

    # Strip whitespace and drop empty entries — an empty string in either
    # list breaks scoring at runtime (``"" in info`` is always True, so the
    # whole search either gets uniformly bonused or uniformly killed). Catch
    # at the boundary before bad data lands in the JSON column.
    preferred = [g.strip() for g in preferred if g and g.strip()]
    excluded = [g.strip() for g in excluded if g and g.strip()]

    FansubPreferenceRepository().set_fansub_prefs(
        series_id=series_id,
        preferred=preferred,
        excluded=excluded,
        bonus=bonus,
        instance_name=request_instance(SERIES),
    )
    return jsonify(
        {
            "series_id": series_id,
            "preferred_groups": preferred,
            "excluded_groups": excluded,
            "bonus": bonus,
        }
    )


@bp.route("/<int(signed=True):series_id>/fansub-prefs", methods=["DELETE"])
def delete_fansub_prefs(series_id: int):
    """Remove fansub preferences for a series (resets to defaults)."""
    FansubPreferenceRepository().delete_fansub_prefs(series_id, request_instance(SERIES))
    return jsonify({"series_id": series_id, "deleted": True})
