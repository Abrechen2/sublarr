"""Provider search functions for subtitle download."""

import logging
import os

from config import get_settings
from translator.output_paths import get_output_path_for_lang
from translator.search_metadata import identity, usable

logger = logging.getLogger(__name__)


def _build_video_query(mkv_path, context=None):
    """Build a VideoQuery from file path and optional context."""
    from providers.base import VideoQuery

    settings = get_settings()
    query = VideoQuery(
        file_path=mkv_path,
        languages=[settings.source_language],
        # Translation sources and target ASS files are dialogue subtitles; a
        # signs & songs track would end up as the full sidecar.
        full_only=True,
    )

    from wanted_search.metadata_enrichers import (
        _enrich_from_filename,
        _enrich_from_radarr,
        _enrich_from_sonarr,
        _enrich_from_standalone_movie,
        _enrich_from_standalone_series,
    )

    ctx = context or {}
    item = {**ctx, "file_path": mkv_path, "id": 0}
    query.sonarr_series_id = ctx.get("sonarr_series_id")
    query.sonarr_episode_id = ctx.get("sonarr_episode_id")
    query.allowed_providers = list(ctx.get("allowed_providers") or [])
    query.scoring_preset = ctx.get("scoring_preset") or ""
    if query.sonarr_episode_id and query.sonarr_series_id:
        _enrich_from_sonarr(query, item)
    elif ctx.get("radarr_movie_id"):
        _enrich_from_radarr(query, item)
    elif ctx.get("standalone_series_id"):
        _enrich_from_standalone_series(query, item)
    elif ctx.get("standalone_movie_id"):
        _enrich_from_standalone_movie(query, item)

    # Incomplete metadata and legacy jobs with IDs only still have the filename.
    for key, value in identity(ctx).items():
        if getattr(query, key) in ("", None):
            setattr(query, key, value)
    episode = bool(
        query.sonarr_episode_id
        or query.series_title
        or query.episode is not None
        or query.season is not None
        or ctx.get("standalone_series_id")
    )
    if (
        episode
        and not query.series_title
        and query.title
        and query.is_episode
        and not query.sonarr_episode_id
    ):
        query.series_title = query.title
    if (episode and not (query.is_episode and query.series_title)) or (
        not episode and not query.title
    ):
        _enrich_from_filename(query, item)
    return query


def _search_providers_for_target_ass(mkv_path, context=None, target_language=None):
    """Search subtitle providers for a target language ASS file.

    Returns:
        str or None: path to downloaded ASS file, or None
    """
    try:
        from providers import get_provider_manager
        from providers.base import (
            ProviderAuthError,
            ProviderRateLimitError,
            SubtitleFormat,
        )

        settings = get_settings()
        tgt_lang = target_language or settings.target_language
        manager = get_provider_manager()

        query = _build_video_query(mkv_path, context)
        if not usable(query):
            logger.info("Skipping target lookup without a usable media identity")
            return None
        query.languages = [tgt_lang]

        result = manager.search_and_download_best(query, format_filter=SubtitleFormat.ASS)
        if result and result.content:
            output_path = get_output_path_for_lang(mkv_path, "ass", tgt_lang)
            # save_subtitle may rewrite the extension when actual format differs
            # from the requested one — always use the return value.
            output_path = manager.save_subtitle(
                result,
                output_path,
                series_id=context.get("sonarr_series_id") if context else None,
                movie_id=context.get("radarr_movie_id") if context else None,
                instance_name=context.get("instance_name") if context else None,
            )
            logger.info("Provider %s delivered target ASS: %s", result.provider_name, output_path)
            return output_path
    except ProviderAuthError as e:
        logger.error("Provider authentication failed — check API keys: %s", e)
    except ProviderRateLimitError as e:
        logger.error("Provider rate limit exceeded — retry later: %s", e)
    except Exception as e:
        logger.warning("Provider search for target ASS failed: %s", e)

    return None


def _search_providers_for_source_sub(mkv_path, context=None, source_languages=None):
    """Search subtitle providers for a subtitle to translate FROM.

    Tries each language in ``source_languages`` (preferred first); for each it
    prefers ASS then any format. This lets Sublarr translate the missing target
    from whatever source language a provider can supply, not only the configured
    default.

    Returns:
        tuple: (path, format, score, source_lang) or (None, None, 0, None)
    """
    try:
        from providers import get_provider_manager
        from providers.base import (
            ProviderAuthError,
            ProviderRateLimitError,
            SubtitleFormat,
        )

        settings = get_settings()
        manager = get_provider_manager()
        base = os.path.splitext(mkv_path)[0]
        series_id = context.get("sonarr_series_id") if context else None
        movie_id = context.get("radarr_movie_id") if context else None

        # De-duplicate while preserving preference order; drop empties.
        langs: list[str] = []
        for lang in source_languages or [settings.source_language]:
            if lang and lang not in langs:
                langs.append(lang)

        from copy import deepcopy

        template = _build_video_query(mkv_path, context)
        if not usable(template):
            logger.info("Skipping source lookup without a usable media identity")
            return None, None, 0, None

        for lang in langs:
            query = deepcopy(template)
            query.languages = [lang]
            result = manager.search_and_download_best(query, preferred_format=SubtitleFormat.ASS)
            if result and result.content:
                ext = result.format.value if result.format.value != "unknown" else "srt"
                # save_subtitle may rewrite the extension — use the returned path
                # so the temp file we hand back actually exists on disk.
                tmp_path = manager.save_subtitle(
                    result,
                    f"{base}.{lang}.{ext}",
                    series_id=series_id,
                    movie_id=movie_id,
                    instance_name=context.get("instance_name") if context else None,
                )
                actual_ext = os.path.splitext(tmp_path)[1].lstrip(".") or ext
                logger.info(
                    "Provider %s delivered source %s (%s): %s (score=%d)",
                    result.provider_name,
                    actual_ext,
                    lang,
                    tmp_path,
                    result.score,
                )
                return tmp_path, actual_ext, result.score, lang
    except ProviderAuthError as e:
        logger.error("Provider authentication failed — check API keys: %s", e)
    except ProviderRateLimitError as e:
        logger.error("Provider rate limit exceeded — retry later: %s", e)
    except Exception as e:
        logger.warning("Provider search for source subtitle failed: %s", e)

    return None, None, 0, None
