"""Library series detail endpoint — GET /library/series/<id>.

Per-series settings (PUT) and glossary-candidate suggestions live in
routes/library/series_settings.py (B1Se split).
"""

import logging

from flask import jsonify

from routes._instance import SERIES, request_instance
from routes.library import bp

logger = logging.getLogger(__name__)


def _episode_title(series_title: str, season: int, episode: int) -> str:
    """Human title for a standalone episode row (falls back to the series name)."""
    if episode:
        return f"{series_title} -- S{season:02d}E{episode:02d}"
    return series_title


# Moved to services.standalone_library (services must not import routes);
# re-exported under the old names for the route modules and tests using them.
from services.standalone_library import (
    allowed_series_files,  # noqa: E402
    standalone_series_video_paths,  # noqa: E402, F401
)


def _profile_source(profile: dict | None, settings) -> tuple[str, str]:
    """The series' translation source: its profile's, else the global one (#80)."""
    from services.profile_service import normalize_source_tag

    # Same reading as the wanted search, so the page shows what is used.
    code = normalize_source_tag((profile or {}).get("source_language")) or ""
    if not code:
        return settings.source_language, settings.source_language_name
    from config_language_data import language_name

    return code, (profile or {}).get("source_language_name") or language_name(code)


def _get_standalone_series_detail(series_id: int, settings) -> dict | None:
    """Build a Sonarr-compatible series detail dict from standalone DB data."""
    import re
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import bindparam, text

    from db import get_db
    from db.profiles import get_profile_for_item
    from db.standalone import get_standalone_series
    from services.media_ids import standalone_key
    from translator import detect_existing_target_for_lang

    series = get_standalone_series(series_id)
    if not series:
        return None

    # The series' own profile assignment (owner key = negated id), else default.
    profile = get_profile_for_item({"standalone_series_id": series_id})
    target_languages = (
        profile.get("target_languages", [settings.target_language])
        if profile
        else [settings.target_language]
    )
    target_language_names = (
        profile.get("target_language_names", [settings.target_language_name])
        if profile
        else [settings.target_language_name]
    )
    profile_name = profile.get("name", "Default") if profile else "Default"
    profile_id = profile.get("id") if profile else None
    source_language, source_language_name = _profile_source(profile, settings)

    db = get_db()
    rows = db.execute(
        text("SELECT * FROM wanted_items WHERE standalone_series_id=:sid ORDER BY file_path"),
        {"sid": series_id},
    ).fetchall()
    wanted_items = [dict(r._mapping) for r in rows]

    # Episode source = the series folder on disk, NOT wanted_items. wanted_items
    # only holds episodes still MISSING a target subtitle; it drains as subs land
    # and churns during a rescan's DELETE+re-INSERT, so a fully-satisfied series
    # would otherwise render "0 episodes". Enumerate the folder and use
    # wanted_items purely to enrich status. The shared enumerator falls back to
    # the wanted paths while the folder is unreachable, and refuses a folder or
    # path outside the series folder / media folder before anything below
    # touches it (subtitle detection, episode rows).
    episode_files = allowed_series_files(series)

    # Map file_path -> wanted_item for enrichment (id, season_episode, existing_sub).
    wanted_by_fp: dict = {}
    for _it in wanted_items:
        _fp = _it.get("file_path", "")
        if _fp and _fp not in wanted_by_fp:
            wanted_by_fp[_fp] = _it

    unique_fps = list({fp for fp, _ in episode_files if fp})

    # Load subtitle_downloads score/provider for all file paths in this series.
    # Named binds via expanding-IN keep this cross-DB (the old `?` + positional
    # list was SQLite-only and silently 500'd on PostgreSQL).
    standalone_scores: dict = {}  # fp -> {lang: (score, provider_name, accepted)}
    if unique_fps:
        try:
            stmt = text(
                "SELECT file_path, language, format, score, provider_name, quality_accepted "
                "FROM subtitle_downloads "
                "WHERE file_path IN :fps AND format != '' "
                "ORDER BY downloaded_at DESC"
            ).bindparams(bindparam("fps", expanding=True))
            rows_sa = db.execute(stmt, {"fps": unique_fps}).fetchall()
            for row in rows_sa:
                sa_path, sa_lang, sa_fmt = row[0], row[1], row[2]
                sa_score, sa_provider = row[3], row[4]
                if sa_fmt:
                    if sa_path not in standalone_scores:
                        standalone_scores[sa_path] = {}
                    if sa_lang not in standalone_scores[sa_path]:
                        standalone_scores[sa_path][sa_lang] = (sa_score, sa_provider, bool(row[5]))
        except Exception as exc:
            logger.warning("subtitle_downloads score query failed: %s", exc, exc_info=True)

    def _detect_subtitles(file_path: str) -> dict:
        """Detect subtitles for a single file across all target languages."""
        result = {}
        for lang in target_languages:
            try:
                detected = detect_existing_target_for_lang(file_path, lang)
                result[lang] = detected or ""
            except Exception:
                result[lang] = ""
        return result

    # Parallel filesystem I/O — 2x+ faster for series with many episodes
    subtitle_map: dict = {}
    if unique_fps:
        with ThreadPoolExecutor(max_workers=min(8, len(unique_fps))) as executor:
            futures = {fp: executor.submit(_detect_subtitles, fp) for fp in unique_fps}
        subtitle_map = {fp: f.result() for fp, f in futures.items()}

    # Embedded tracks from the ffprobe cache (Forgejo #35). Main thread: the
    # pool above has no app context, and a series page must never probe.
    from services.embedded_subtitles import cached_embedded_formats, merge_subtitle_format

    embedded_sa = cached_embedded_formats(unique_fps, list(target_languages))
    for _fp, _langs in embedded_sa.items():
        _detected = subtitle_map.setdefault(_fp, {})
        for _lang, _embedded in _langs.items():
            _detected[_lang] = merge_subtitle_format(_detected.get(_lang, ""), _embedded)

    # 0.71.0 Phase 8 — wanted_items.existing_sub fallback keyed by file_path.
    # Maps file_path → {lang: existing_sub} so embedded_srt/embedded_ass fills
    # the gap where the filesystem sidecar hasn't been written yet. Mirrors
    # the Sonarr path's wanted_fallback merge at line ~357.
    wanted_fallback_sa: dict = {}
    for _it in wanted_items:
        _fp = _it.get("file_path", "")
        _lang = _it.get("target_language") or ""
        _existing = _it.get("existing_sub") or ""
        if _fp and _lang and _existing:
            wanted_fallback_sa.setdefault(_fp, {})[_lang] = _existing

    # Stable episode ids (services/media_ids.py): every file gets a
    # standalone_episodes row and the API id is its negated id — the same for
    # wanted and satisfied episodes, unchanged by rescans.
    from services.standalone_library import ensure_episode_ids

    episode_row_ids = ensure_episode_ids(series_id, [(fp, p) for fp, p in episode_files if fp])

    episodes = []
    seen: set = set()
    for fp, parsed in episode_files:
        if not fp or fp in seen:
            continue
        seen.add(fp)
        wi = wanted_by_fp.get(fp)

        # Season/episode: prefer the parsed filesystem metadata, else the
        # wanted_item's season_episode string.
        season, episode = 0, 0
        if parsed and parsed.get("episode") is not None:
            season = int(parsed.get("season") or 0)
            episode = int(parsed.get("episode") or 0)
        elif wi and wi.get("season_episode"):
            m = re.match(r"S(\d+)E(\d+)", wi["season_episode"], re.IGNORECASE)
            if m:
                season, episode = int(m.group(1)), int(m.group(2))

        fs_subs = subtitle_map.get(fp, {})
        subtitles = {}
        for lang in target_languages:
            fs = fs_subs.get(lang, "") if fs_subs else ""
            subtitles[lang] = fs or wanted_fallback_sa.get(fp, {}).get(lang, "")
        ep_scores_sa = standalone_scores.get(fp, {})

        ep_id = standalone_key(episode_row_ids[fp])
        title = (wi.get("title") if wi else "") or _episode_title(
            series.get("title", ""), season, episode
        )
        episodes.append(
            {
                "id": ep_id,
                "season": season,
                "episode": episode,
                "title": title,
                "has_file": True,
                "file_path": fp,
                "subtitles": subtitles,
                "subtitle_scores": {
                    lang: ep_scores_sa.get(lang, (None, None))[0] for lang in subtitles
                },
                "subtitle_providers": {
                    lang: ep_scores_sa.get(lang, (None, None))[1] for lang in subtitles
                },
                "subtitle_quality_accepted": {
                    lang: ep_scores_sa.get(lang, (None, None, False))[2] for lang in subtitles
                },
                "audio_languages": [],
                "monitored": True,
                "source": "standalone",
                "standalone_id": episode_row_ids[fp],
                # The wanted row the skip/accept buttons act on, if any.
                "wanted_id": wi.get("id") if wi else None,
            }
        )

    episodes.sort(key=lambda e: (e["season"], e["episode"], e["file_path"]))

    poster = f"/api/v1/standalone/series/{series_id}/poster" if series.get("poster_url") else ""

    # The cleanup switch is saved under the owner key (PATCH
    # /series/<id>/settings from this page sends the negative id); without a
    # row it inherits the global default.
    from services.foreign_track_cleanup import should_cleanup_foreign_tracks

    global_default = bool(getattr(settings, "cleanup_foreign_tracks_default", False))
    cleanup_override: bool | None = None
    # AniDB absolute order lives in the same row (PUT /library/series/<id>/settings).
    absolute_order = False
    try:
        from db.models.core import SeriesSettings
        from services.standalone_owner_keys import get_row

        settings_row = get_row(SeriesSettings, standalone_key(series_id))
        if settings_row is not None:
            cleanup_override = settings_row.cleanup_foreign_tracks
            absolute_order = bool(settings_row.absolute_order)
    except Exception as exc:
        logger.debug("Could not load series settings for standalone %d: %s", series_id, exc)

    return {
        # Negative wire id (the source flag); the row id is standalone_id.
        "id": standalone_key(series_id),
        "standalone_id": series_id,
        "title": series.get("title", ""),
        "year": series.get("year"),
        "path": series.get("folder_path", ""),
        "poster": poster,
        "fanart": "",
        "overview": "",
        "status": series.get("status", "continuing"),
        "season_count": len({e["season"] for e in episodes if e["episode"]})
        or (series.get("season_count") or 0),
        "episode_count": len(episodes),
        "episode_file_count": len(episodes),
        "tags": [],
        "profile_name": profile_name,
        "profile_id": profile_id,
        "target_languages": target_languages,
        "target_language_names": target_language_names,
        "source_language": source_language,
        "source_language_name": source_language_name,
        "absolute_order": absolute_order,
        "cleanup_foreign_tracks_override": cleanup_override,
        "cleanup_foreign_tracks_effective": should_cleanup_foreign_tracks(
            series_override=cleanup_override, global_default=global_default
        ),
        "episodes": episodes,
        "source": "standalone",
    }


@bp.route("/library/series/<int(signed=True):series_id>", methods=["GET"])
def get_series_detail(series_id):
    """Get detailed series info with episodes and subtitle status.
    ---
    get:
      tags:
        - Library
      summary: Get series detail
      description: Returns detailed series information including all episodes with subtitle status per target language.
      security:
        - apiKeyAuth: []
      parameters:
        - in: path
          name: series_id
          required: true
          schema:
            type: integer
          description: Sonarr series ID, or a negative standalone series ID
      responses:
        200:
          description: Series detail
          content:
            application/json:
              schema:
                type: object
                properties:
                  id:
                    type: integer
                  title:
                    type: string
                  year:
                    type: integer
                  path:
                    type: string
                  poster:
                    type: string
                  profile_name:
                    type: string
                  target_languages:
                    type: array
                    items:
                      type: string
                  episodes:
                    type: array
                    items:
                      type: object
                      additionalProperties: true
        404:
          description: Series not found
        503:
          description: Sonarr not configured
    """
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import bindparam, text

    from arr_errors import outages_raise
    from config import get_settings, map_path
    from db import get_db
    from db.profiles import get_default_profile, get_series_profile
    from services.media_ids import resolve_series_ref
    from sonarr_client import get_sonarr_client
    from translator import detect_existing_target_for_lang

    settings = get_settings()

    ref = resolve_series_ref(series_id)
    if ref.is_standalone:
        standalone_response = _get_standalone_series_detail(ref.id, settings)
        if standalone_response is not None:
            return jsonify(standalone_response)
        if series_id < 0:
            return jsonify({"error": "Series not found"}), 404
        return jsonify({"error": "Sonarr not configured"}), 503

    instance = request_instance(SERIES)
    sonarr = get_sonarr_client(instance)

    with outages_raise():
        series = sonarr.get_series_by_id(series_id)
    if not series:
        return jsonify({"error": "Series not found"}), 404

    # Get language profile for this series
    profile = get_series_profile(series_id, instance)
    if not profile:
        profile = get_default_profile()
    target_languages = (
        profile.get("target_languages", [settings.target_language])
        if profile
        else [settings.target_language]
    )
    target_language_names = (
        profile.get("target_language_names", [settings.target_language_name])
        if profile
        else [settings.target_language_name]
    )
    profile_name = profile.get("name", "Default") if profile else "Default"
    profile_id = profile.get("id") if profile else None
    source_language, source_language_name = _profile_source(profile, settings)

    # Get all episodes + episode files in parallel
    # /episode?seriesId=X does NOT include episodeFile details in Sonarr v3,
    # so we fetch /episodefile?seriesId=X separately to get paths and mediaInfo.
    with outages_raise():  # an outage in between must not show a series without episodes
        episodes_raw = sonarr.get_episodes(series_id)
        ep_file_map = sonarr.get_episode_files_by_series(series_id)  # fileId -> file info

    # Build episodeId -> file info mapping via episodeFileId on each episode
    ep_id_to_file: dict = {}
    for ep in episodes_raw:
        if ep.get("hasFile") and ep.get("episodeFileId"):
            file_info = ep_file_map.get(ep["episodeFileId"])
            if file_info and file_info.get("path"):
                ep_id_to_file[ep["id"]] = file_info

    # Collect file paths for episodes that need subtitle detection
    episodes_to_check = {ep_id: info["path"] for ep_id, info in ep_id_to_file.items()}

    def _detect_subtitles(file_path: str) -> dict:
        mapped = map_path(file_path)
        return {
            lang: detect_existing_target_for_lang(mapped, lang) or "" for lang in target_languages
        }

    # Parallel filesystem I/O — ~8x faster for series with many episodes
    subtitle_map: dict = {}
    if episodes_to_check:
        with ThreadPoolExecutor(max_workers=min(8, len(episodes_to_check))) as executor:
            futures = {
                ep_id: executor.submit(_detect_subtitles, path)
                for ep_id, path in episodes_to_check.items()
            }
        subtitle_map = {ep_id: f.result() for ep_id, f in futures.items()}

    # Embedded tracks from the ffprobe cache (Forgejo #35). Main thread: the
    # pool above has no app context, and a series page must never probe.
    from services.embedded_subtitles import cached_embedded_formats, merge_subtitle_format

    _mapped_by_ep = {ep_id: map_path(path) for ep_id, path in episodes_to_check.items()}
    embedded = cached_embedded_formats(list(_mapped_by_ep.values()), list(target_languages))
    for ep_id, mapped in _mapped_by_ep.items():
        for lang, embedded_fmt in embedded.get(mapped, {}).items():
            detected = subtitle_map.setdefault(ep_id, {})
            detected[lang] = merge_subtitle_format(detected.get(lang, ""), embedded_fmt)

    # Fallback 1: subtitle_downloads — records saved at download time with format
    # Uses the same mapped paths as wanted_search, so path-mapping is consistent.
    # Most recent download per (file_path, language) wins.
    ep_id_to_mapped: dict = {}  # ep_id -> local mapped path (used in response + DB lookup)
    history_fallback: dict = {}  # ep_id -> {lang: format}
    history_scores: dict = {}  # ep_id -> {lang: (score, provider_name, accepted)}
    if ep_id_to_file:
        try:
            ep_id_to_mapped = {
                ep_id: map_path(info["path"]) for ep_id, info in ep_id_to_file.items()
            }
            mapped_to_ep_id = {v: k for k, v in ep_id_to_mapped.items()}
            paths = list(mapped_to_ep_id.keys())
            conn = get_db()
            stmt = text(
                "SELECT file_path, language, format, score, provider_name, quality_accepted "
                "FROM subtitle_downloads "
                "WHERE file_path IN :paths AND format != '' "
                "ORDER BY downloaded_at DESC"
            ).bindparams(bindparam("paths", expanding=True))
            rows = conn.execute(stmt, {"paths": paths}).fetchall()
            for row in rows:
                path, lang, fmt = row[0], row[1], row[2]
                score, provider_name = row[3], row[4]
                ep_id = mapped_to_ep_id.get(path)
                if ep_id and fmt:
                    if ep_id not in history_fallback:
                        history_fallback[ep_id] = {}
                    if ep_id not in history_scores:
                        history_scores[ep_id] = {}
                    # First row per lang = most recent (ORDER BY downloaded_at DESC)
                    if lang not in history_fallback[ep_id]:
                        history_fallback[ep_id][lang] = fmt
                    if lang not in history_scores[ep_id]:
                        history_scores[ep_id][lang] = (score, provider_name, bool(row[5]))
        except Exception as exc:
            logger.warning("subtitle_downloads score query failed: %s", exc, exc_info=True)

    # Fallback 2: wanted_items.existing_sub — covers embedded_srt/embedded_ass
    # detected by the scanner but not findable via filesystem check.
    ep_ids = [ep["id"] for ep in episodes_raw]
    wanted_fallback: dict = {}  # ep_id -> {lang: existing_sub}
    if ep_ids:
        try:
            conn = get_db()
            stmt = text(
                "SELECT sonarr_episode_id, target_language, existing_sub "
                "FROM wanted_items WHERE sonarr_episode_id IN :ep_ids"
            ).bindparams(bindparam("ep_ids", expanding=True))
            rows = conn.execute(stmt, {"ep_ids": ep_ids}).fetchall()
            for row in rows:
                eid, lang, existing = row[0], row[1], row[2]
                if eid not in wanted_fallback:
                    wanted_fallback[eid] = {}
                if existing:
                    wanted_fallback[eid][lang] = existing
        except Exception as exc:
            logger.warning(
                "Failed to load wanted fallback for series episodes: %s", exc, exc_info=True
            )

    episodes = []
    for ep in episodes_raw:
        has_file = ep.get("hasFile", False)
        ep_id = ep.get("id")
        file_info = ep_id_to_file.get(ep_id)
        file_path = ep_id_to_mapped.get(ep_id, "")
        file_subtitles = subtitle_map.get(ep_id, {})

        # Merge: filesystem (primary) → download history → scanner/embedded fallback
        subtitles = {}
        for lang in target_languages:
            file_result = file_subtitles.get(lang, "")
            if file_result:
                subtitles[lang] = file_result  # filesystem: ground truth
            elif lang in history_fallback.get(ep_id, {}):
                subtitles[lang] = history_fallback[ep_id][lang]  # provider download record
            elif lang in wanted_fallback.get(ep_id, {}):
                subtitles[lang] = wanted_fallback[ep_id][lang]  # embedded sub (scanner)
            else:
                subtitles[lang] = ""

        # Audio languages from episodefile mediaInfo
        audio_languages = []
        if file_info:
            media_info = file_info.get("mediaInfo", {})
            audio_lang = media_info.get("audioLanguages", "")
            if audio_lang:
                audio_languages = [a.strip() for a in audio_lang.split("/") if a.strip()]

        ep_scores = history_scores.get(ep_id, {})
        episodes.append(
            {
                "id": ep.get("id"),
                "season": ep.get("seasonNumber", 0),
                "episode": ep.get("episodeNumber", 0),
                "title": ep.get("title", ""),
                "has_file": has_file,
                "file_path": file_path or "",
                "subtitles": subtitles,
                "subtitle_scores": {
                    lang: ep_scores.get(lang, (None, None))[0] for lang in subtitles
                },
                "subtitle_providers": {
                    lang: ep_scores.get(lang, (None, None))[1] for lang in subtitles
                },
                "subtitle_quality_accepted": {
                    lang: ep_scores.get(lang, (None, None, False))[2] for lang in subtitles
                },
                "audio_languages": audio_languages,
                "monitored": ep.get("monitored", False),
            }
        )

    # Get poster and fanart
    poster = ""
    fanart = ""
    for img in series.get("images", []):
        if img.get("coverType") == "poster":
            poster = img.get("remoteUrl", "")
        elif img.get("coverType") == "fanart":
            fanart = img.get("remoteUrl", "")

    # Get tags
    tag_list = sonarr.get_tags()
    tag_map = {t["id"]: t["label"] for t in tag_list}
    tags = [tag_map.get(tid, str(tid)) for tid in series.get("tags", [])]

    # Derive counts from the already-fetched episode list — more reliable than
    # Sonarr's statistics (which can be 0 from the single-series endpoint).
    regular_episodes = [ep for ep in episodes if ep["season"] > 0]
    _episode_count = len(regular_episodes)
    _episode_file_count = sum(1 for ep in regular_episodes if ep["has_file"])
    _season_count = len({ep["season"] for ep in regular_episodes})

    # Load series-level settings (absolute_order flag for AniDB episode order)
    absolute_order = False
    try:
        from db.repositories.anidb import AnidbRepository

        absolute_order = AnidbRepository().get_absolute_order(series_id, instance)
    except Exception as _e:
        logger.debug("Could not load series settings for %d: %s", series_id, _e)

    # Load processing config override + cleanup_foreign_tracks override for this series
    import json as _json

    from services.foreign_track_cleanup import should_cleanup_foreign_tracks

    processing_config: dict = {}
    cleanup_override: bool | None = None
    try:
        from db.models.core import SeriesSettings
        from services.standalone_owner_keys import get_row

        row = get_row(SeriesSettings, series_id, instance)
        if row:
            if row.processing_config:
                processing_config = _json.loads(row.processing_config)
            cleanup_override = row.cleanup_foreign_tracks
    except Exception as _e:
        logger.debug("Could not load series settings for %d: %s", series_id, _e)

    global_default = bool(getattr(settings, "cleanup_foreign_tracks_default", False))
    cleanup_effective = should_cleanup_foreign_tracks(
        series_override=cleanup_override, global_default=global_default
    )

    return jsonify(
        {
            "id": series.get("id"),
            "instance": instance,
            "title": series.get("title", ""),
            "year": series.get("year"),
            "path": series.get("path", ""),
            "poster": poster,
            "fanart": fanart,
            "overview": series.get("overview", ""),
            "status": series.get("status", ""),
            "season_count": _season_count,
            "episode_count": _episode_count,
            "episode_file_count": _episode_file_count,
            "tags": tags,
            "profile_name": profile_name,
            "profile_id": profile_id,
            "target_languages": target_languages,
            "target_language_names": target_language_names,
            "source_language": source_language,
            "source_language_name": source_language_name,
            "absolute_order": absolute_order,
            "cleanup_foreign_tracks_override": cleanup_override,
            "cleanup_foreign_tracks_effective": cleanup_effective,
            "processing_config": processing_config,
            "episodes": episodes,
        }
    )
