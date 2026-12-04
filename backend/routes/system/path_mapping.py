"""GET /api/v1/path-mapping/suggest — read-only path_mapping suggestions."""

import logging

from flask import jsonify

from routes.system import bp
from services.path_mapping_suggest import collect_suggestions

logger = logging.getLogger(__name__)


def _gather_clients() -> tuple[dict, dict, dict]:
    """Enabled media servers plus every configured Sonarr and Radarr client."""
    from config import get_radarr_instances, get_sonarr_instances
    from mediaserver import get_media_server_manager
    from radarr_client import get_radarr_client
    from sonarr_client import get_sonarr_client

    manager = get_media_server_manager()
    if not manager._instances:
        manager.load_instances()
    media = {
        key: inst
        for key, inst in manager._instances.items()
        if manager._instance_enabled.get(key, True)
    }
    sonarr = {i["name"]: get_sonarr_client(i["name"]) for i in get_sonarr_instances()}
    radarr = {i["name"]: get_radarr_client(i["name"]) for i in get_radarr_instances()}
    return (
        media,
        {n: c for n, c in sonarr.items() if c},
        {n: c for n, c in radarr.items() if c},
    )


@bp.route("/path-mapping/suggest", methods=["GET"])
def path_mapping_suggest():
    """Suggest path_mapping pairs from the media server's library folders.

    Nothing is saved; the response only carries the proposals and their evidence.
    """
    media, sonarr, radarr = _gather_clients()
    return jsonify(collect_suggestions(media, sonarr, radarr))
