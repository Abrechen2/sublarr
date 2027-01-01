"""Unified trash overview endpoint.

GET /api/v1/trash
    Returns both sidecar batches (soft-deleted subtitle files) and MKV backups
    (remux backups) in a single response with retention config and totals.

Response shape:
{
  "sidecar_batches": [...],   # from /library/trash
  "mkv_backups": [...],       # from /remux/backups
  "total_size_bytes": int,
  "retention": {
    "subtitle_trash_days": int,
    "mkv_backup_days": int,
  }
}
"""

import logging

from flask import Blueprint, jsonify

from config import get_settings

bp = Blueprint("trash", __name__, url_prefix="/api/v1")
logger = logging.getLogger(__name__)


@bp.route("/trash", methods=["GET"])
def get_trash_overview():
    """Return sidecar batches + MKV backups with retention config and totals."""
    settings = get_settings()
    subtitle_days = getattr(settings, "subtitle_trash_retention_days", 30)
    mkv_days = getattr(settings, "remux_backup_retention_days", 7)
    media_path = getattr(settings, "media_path", "/media")

    # ── Sidecar batches ────────────────────────────────────────────────────────
    sidecar_batches = _get_sidecar_batches(media_path, subtitle_days)

    # ── MKV backups ────────────────────────────────────────────────────────────
    mkv_backups = _get_mkv_backups(mkv_days)

    total_sidecar = sum(b.get("size_bytes", 0) for b in sidecar_batches)
    total_mkv = sum(b.get("size_bytes", 0) for b in mkv_backups)

    return jsonify(
        {
            "sidecar_batches": sidecar_batches,
            "mkv_backups": mkv_backups,
            "total_size_bytes": total_sidecar + total_mkv,
            "retention": {
                "subtitle_trash_days": subtitle_days,
                "mkv_backup_days": mkv_days,
            },
        }
    ), 200


# ── Private helpers ────────────────────────────────────────────────────────────


def _get_sidecar_batches(media_path: str, retention_days: int) -> list[dict]:
    """Sidecar trash batches, the same list as GET /library/trash."""
    from routes.subtitles.trash import sidecar_batches

    return sidecar_batches(media_path, retention_days)


def _get_mkv_backups(retention_days: int) -> list[dict]:
    """Collect MKV backup entries from remux trash directories."""
    try:
        from remux.backup_cleanup import list_backups
        from routes.remux import _trash_paths
    except ImportError:
        logger.warning("Could not import MKV backup helpers")
        return []

    try:
        return list_backups(_trash_paths(), retention_days=retention_days)
    except Exception as exc:
        logger.warning("Failed to list MKV backups: %s", exc)
        return []
