"""Library list endpoint — GET /library."""

import logging
from urllib.parse import quote

from flask import jsonify, request

from routes._instance import MOVIE, SERIES, configured_instance_names, request_instance
from routes.library import bp

logger = logging.getLogger(__name__)

# Directory names commonly used by media servers / scrapers for extras that
# are NOT the main movie file. When a standalone-scanned movie's file_path
# lives under one of these segments, the entry is almost always a sample,
# trailer, or featurette and should be excluded from the library list. Path-
# based detection replaces the older title-blacklist approach which produced
# false positives on real movies literally titled "Movie", "Sample", etc.
_EXTRAS_PATH_MARKERS = frozenset(
    {
        "sample",
        "samples",
        "trailer",
        "trailers",
        "featurette",
        "featurettes",
        "extras",
        "extra",
        "behind the scenes",
        "deleted scenes",
        "interviews",
        "bonus",
        "bonus features",
    }
)


def _looks_like_extras(file_path: str) -> bool:
    """Return True if any path segment matches an extras-folder convention."""
    if not file_path:
        return False
    normalised = file_path.replace("\\", "/").lower()
    return any(segment.strip() in _EXTRAS_PATH_MARKERS for segment in normalised.split("/"))


def _effective_instance(kind: str, param: str) -> tuple[str | None, str | None]:
    """(name to tag the titles with, name to filter the per-instance counts by).

    The tag is the addressed instance or the default one (None without any). The
    filter is None on a single-instance install, which must stay unscoped.
    """
    names = configured_instance_names(kind)
    name = request_instance(kind, param) or (names[0] if names else None)
    return name, (name if len(names) > 1 else None)


@bp.route("/library/instances", methods=["GET"])
def get_library_instances():
    """The configured Sonarr and Radarr instances, their default and webhook paths.
    ---
    get:
      tags:
        - Library
      summary: Configured Sonarr/Radarr instances
      description: Names of the configured instances, the default (first) one of each kind and the per-instance webhook path.
      security:
        - apiKeyAuth: []
      responses:
        200:
          description: Instances
    """
    sonarr = configured_instance_names(SERIES)
    radarr = configured_instance_names(MOVIE)

    def _urls(kind: str, names: list[str]) -> dict:
        return {n: f"/api/v1/webhook/{kind}?instance={quote(n, safe='')}" for n in names}

    return jsonify(
        {
            "sonarr": sonarr,
            "radarr": radarr,
            "default": {
                "sonarr": sonarr[0] if sonarr else None,
                "radarr": radarr[0] if radarr else None,
            },
            "webhook_urls": {
                "sonarr": _urls("sonarr", sonarr),
                "radarr": _urls("radarr", radarr),
            },
        }
    )


@bp.route("/library", methods=["GET"])
def get_library():
    """Get series/movies with subtitle status, profile assignments, and missing counts.
    ---
    get:
      tags:
        - Library
      summary: Get library
      description: Returns all series and movies from Sonarr/Radarr with subtitle status, language profile assignments, and missing subtitle counts.
      security:
        - apiKeyAuth: []
      parameters:
        - in: query
          name: kind
          schema:
            type: string
            enum: [series, movies]
          description: Limit work to one collection. Both are returned by default.
        - in: query
          name: sonarr_instance
          schema:
            type: string
          description: Sonarr instance to list (default instance when absent or unknown)
        - in: query
          name: radarr_instance
          schema:
            type: string
          description: Radarr instance to list (default instance when absent or unknown)
        - in: query
          name: refresh
          schema:
            type: string
            enum: ["1"]
          description: Bypass the short-lived cache of the Sonarr/Radarr listing
      responses:
        200:
          description: Library data
          content:
            application/json:
              schema:
                type: object
                properties:
                  series:
                    type: array
                    items:
                      type: object
                      additionalProperties: true
                  movies:
                    type: array
                    items:
                      type: object
                      additionalProperties: true
    """
    from db.profiles import get_default_profile, get_series_profile_map
    from db.wanted import get_series_low_score_counts, get_series_missing_counts

    kind = request.args.get("kind")
    if kind not in (None, "series", "movies"):
        return jsonify(error="kind must be series or movies"), 400
    refresh = request.args.get("refresh") == "1"
    result = {"series": [], "movies": []}
    sonarr_returned = False
    radarr_returned = False
    sonarr_name, sonarr_filter = _effective_instance(SERIES, "sonarr_instance")
    radarr_name, _ = _effective_instance(MOVIE, "radarr_instance")

    try:
        from sonarr_client import get_sonarr_client

        sonarr = get_sonarr_client(sonarr_name) if kind != "movies" else None
        if sonarr:
            series_list = sonarr.library_cache.get(
                lambda: sonarr.get_library_info(anime_only=False), force=refresh
            )
            sonarr_returned = bool(series_list)
            # Enrich with profile assignments and missing counts
            profile_map = get_series_profile_map(sonarr_name)
            missing_map = get_series_missing_counts(sonarr_filter)
            low_score_map = get_series_low_score_counts(instance_name=sonarr_filter)
            default_profile = None
            for s in series_list:
                sid = s["id"]
                s["instance"] = sonarr_name
                if sid in profile_map:
                    s["profile_id"] = profile_map[sid]["profile_id"]
                    s["profile_name"] = profile_map[sid]["profile_name"]
                else:
                    if default_profile is None:
                        default_profile = get_default_profile()
                    s["profile_id"] = default_profile.get("id", 0) if default_profile else 0
                    s["profile_name"] = (
                        default_profile.get("name", "Default") if default_profile else "Default"
                    )
                s["missing_count"] = missing_map.get(sid, 0)
                s["low_score_count"] = low_score_map.get(sid, 0)
            result["series"] = series_list
    except Exception as e:
        logger.warning("Failed to get Sonarr library: %s", e)

    try:
        from radarr_client import get_radarr_client

        radarr = get_radarr_client(radarr_name) if kind != "series" else None
        if radarr:
            radarr_movies = radarr.library_cache.get(
                lambda: radarr.get_library_info(anime_only=False), force=refresh
            )
            radarr_returned = bool(radarr_movies)
            for m in radarr_movies:
                m["instance"] = radarr_name
            result["movies"] = radarr_movies
    except Exception as e:
        logger.warning("Failed to get Radarr library: %s", e)

    # Augment with standalone data on a per-side basis. Previously this branch
    # only fired when BOTH Sonarr and Radarr returned empty, which silently
    # dropped standalone movies in mixed deployments (e.g. Sonarr-managed
    # series + standalone-scan a separate movie folder). Now each side falls
    # back independently so a Sonarr-only or Radarr-only setup keeps the other
    # side populated from standalone.
    need_standalone_series = kind != "movies" and not sonarr_returned
    need_standalone_movies = kind != "series" and not radarr_returned
    if need_standalone_series or need_standalone_movies:
        try:
            from sqlalchemy import text

            from config import is_standalone_mode
            from db import get_db
            from db.profiles import get_default_profile, get_series_profile_map
            from db.standalone import get_standalone_movies, get_standalone_series
            from services.media_ids import standalone_key

            if is_standalone_mode():
                default_profile = get_default_profile()
                profile_id = default_profile.get("id", 0) if default_profile else 0
                profile_name = (
                    default_profile.get("name", "Default") if default_profile else "Default"
                )
                # Standalone assignments live under the owner key (negated id).
                standalone_profiles = get_series_profile_map()

                db = get_db()

                if need_standalone_series:
                    series_missing_rows = db.execute(
                        text(
                            "SELECT standalone_series_id, COUNT(*) FROM wanted_items "
                            "WHERE standalone_series_id IS NOT NULL AND status='wanted' "
                            "GROUP BY standalone_series_id"
                        )
                    ).fetchall()
                    series_missing_map = {row[0]: row[1] for row in series_missing_rows}
                    series_low_score_map = get_series_low_score_counts(standalone=True)

                    for s in get_standalone_series():
                        # Use the API endpoint for local posters (browser can't load file:// URLs)
                        poster = (
                            f"/api/v1/standalone/series/{s['id']}/poster"
                            if s.get("poster_url")
                            else ""
                        )
                        assigned = standalone_profiles.get(standalone_key(s["id"])) or {}
                        result["series"].append(
                            {
                                # Negative wire id = standalone (the source flag).
                                "id": standalone_key(s["id"]),
                                "standalone_id": s["id"],
                                "title": s["title"],
                                "year": s.get("year"),
                                "seasons": s.get("season_count") or 0,
                                "episodes": s.get("episode_count") or 0,
                                "episodes_with_files": s.get("episode_count") or 0,
                                "path": s.get("folder_path", ""),
                                "poster": poster,
                                "status": "continuing",
                                "profile_id": assigned.get("profile_id", profile_id),
                                "profile_name": assigned.get("profile_name", profile_name),
                                "missing_count": series_missing_map.get(s["id"], 0),
                                "low_score_count": series_low_score_map.get(s["id"], 0),
                                "is_anime": bool(s.get("is_anime")),
                                "source": "standalone",
                            }
                        )

                if need_standalone_movies:
                    movie_missing_rows = db.execute(
                        text(
                            "SELECT standalone_movie_id, COUNT(*) FROM wanted_items "
                            "WHERE standalone_movie_id IS NOT NULL AND status='wanted' "
                            "GROUP BY standalone_movie_id"
                        )
                    ).fetchall()
                    movie_missing_map = {row[0]: row[1] for row in movie_missing_rows}

                    for m in get_standalone_movies():
                        title = m.get("title", "")
                        if not title:
                            continue
                        # Path-based heuristic — skip files that live under
                        # extras directories (Sample/Trailer/Featurette/...).
                        # Replaces the older title-blacklist that rejected real
                        # movies literally titled "Movie" / "Sample" / etc.
                        if _looks_like_extras(m.get("file_path", "")):
                            continue
                        movie_poster = (
                            f"/api/v1/standalone/movies/{m['id']}/poster"
                            if m.get("poster_url")
                            else ""
                        )
                        result["movies"].append(
                            {
                                "id": standalone_key(m["id"]),
                                "standalone_id": m["id"],
                                "title": title,
                                "year": m.get("year"),
                                "has_file": True,
                                "path": m.get("file_path", ""),
                                "poster": movie_poster,
                                "status": "released",
                                "missing_count": movie_missing_map.get(m["id"], 0),
                                "source": "standalone",
                            }
                        )
        except Exception as e:
            logger.warning("Failed to get standalone library: %s", e)

    return jsonify(result)
