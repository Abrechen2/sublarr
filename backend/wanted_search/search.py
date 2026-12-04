"""Wanted search — provider search functions."""

import copy
import logging

from config import get_settings
from db.wanted import get_wanted_item, update_wanted_search
from providers import get_provider_manager
from providers.base import SubtitleFormat
from services.standalone_library import wanted_item_path_refusal
from wanted_search.metadata import build_query_from_wanted
from wanted_search.scoring import (
    _apply_fansub_rules,
    _apply_release_group_tiers,
    _get_priority_key,
)

logger = logging.getLogger(__name__)


def _safe_provider_filename(filename: str | None) -> str:
    """Sanitise a provider-supplied filename before exposing it via the API (P2).

    Many provider adapters set ``result.filename`` straight from the upstream
    JSON/HTML response. The value is metadata only — the on-disk path is
    constructed by the caller and gated by ``is_safe_path`` — but it still
    leaves the backend through the search endpoints and is rendered by the
    frontend. Path-traversal sequences and control bytes have no business
    in that response, so we run every filename through werkzeug's
    ``secure_filename`` at this single boundary instead of patching all 15+
    provider adapters individually.
    """
    if not filename:
        return ""
    from werkzeug.utils import secure_filename

    return secure_filename(filename) or ""


def _result_to_dict(result) -> dict:
    """Convert a SubtitleResult to a JSON-serializable dict."""
    return {
        "provider": result.provider_name,
        "subtitle_id": result.subtitle_id,
        "language": result.language,
        "format": result.format.value,
        "filename": _safe_provider_filename(result.filename),
        "release_info": result.release_info,
        "score": result.score,
        "score_breakdown": result.score_breakdown,
        "hearing_impaired": result.hearing_impaired,
        "forced": result.forced,
        "kind": result.kind,
        "machine_translated": getattr(result, "machine_translated", False),
        "mt_confidence": getattr(result, "mt_confidence", 0.0),
        "uploader_trust_bonus": getattr(result, "uploader_trust", 0.0),
        "matches": list(result.matches),
    }


def _result_to_dict_interactive(result) -> dict:
    """Convert a SubtitleResult to a JSON-serializable dict for the interactive search API.

    Uses provider_name key (not provider) for consistency with the download-specific endpoint.
    """
    return {
        "provider_name": result.provider_name,
        "subtitle_id": result.subtitle_id,
        "language": result.language,
        "format": result.format.value,
        "filename": _safe_provider_filename(result.filename),
        "release_info": result.release_info,
        "score": result.score,
        "score_breakdown": result.score_breakdown,
        "hearing_impaired": result.hearing_impaired,
        "forced": result.forced,
        "kind": result.kind,
        "matches": list(result.matches),
        "machine_translated": getattr(result, "machine_translated", False),
        "mt_confidence": getattr(result, "mt_confidence", 0.0),
        "uploader_trust_bonus": getattr(result, "uploader_trust", 0.0),
        "uploader_name": getattr(result, "uploader_name", ""),
    }


def search_wanted_item(item_id: int) -> dict:
    """Search providers for a single wanted item.

    Priority order:
    1. target_language ASS (e.g. de.ass) - absolute priority
    2. source_language ASS (e.g. en.ass) - for LLM translation
    3. target_language SRT (e.g. de.srt)
    4. source_language SRT (e.g. en.srt) - for LLM translation

    Returns:
        dict: {wanted_id, target_results, source_results}
    """
    item = get_wanted_item(item_id)
    if not item:
        return {"error": "Item not found", "wanted_id": item_id}
    refusal = wanted_item_path_refusal(item)
    if refusal:
        return {"error": refusal, "wanted_id": item_id}

    settings = get_settings()
    manager = get_provider_manager()
    item_lang = item.get("target_language") or settings.target_language
    from wanted_search.process import _item_source_language

    source_lang = _item_source_language(item, settings)  # #80: the profile's direction

    # Build the target query once; derive the source query as a copy so the
    # enrichment pipeline (Sonarr HTTP, guessit, AniDB/AniList, file hash)
    # runs a single time per item.
    target_query = build_query_from_wanted(item)
    target_query.languages = [item_lang]

    # Provider profile: restrict providers + swap the scoring weight set.
    # Applied before the deepcopy so the source query inherits both.
    from wanted_search.process import _load_profile_filters

    _pf = _load_profile_filters(item, item_id)
    target_query.allowed_providers = list(_pf.get("enabled_providers") or [])
    target_query.scoring_preset = _pf.get("scoring_preset", "") or ""

    source_query = copy.deepcopy(target_query)
    source_query.languages = [source_lang]

    # Per-series format requirement: "require_ass" skips the SRT searches
    # (3+4) entirely so no SRT candidates are ever offered for this series.
    from services.media_ids import series_key_for_item
    from services.series_format import REQUIRE_ASS, get_series_format_requirement

    # Sonarr id, or the owner key of a standalone series.
    series_key = series_key_for_item(item)
    require_ass = (
        get_series_format_requirement(series_key, item.get("instance_name")) == REQUIRE_ASS
    )
    if require_ass:
        logger.info("Wanted %d: series requires ASS subtitles, skipping SRT searches", item_id)

    all_results = []

    # Search 1: target_language ASS (Priority 1)
    try:
        results = manager.search(target_query, format_filter=SubtitleFormat.ASS)
        all_results.extend([_result_to_dict(r) for r in results[:20]])
    except Exception as e:
        logger.warning("Target ASS search failed for wanted %d: %s", item_id, e, exc_info=True)
        # Continue with other searches - don't fail entire operation

    # Search 2: source_language ASS (Priority 2)
    try:
        results = manager.search(source_query, format_filter=SubtitleFormat.ASS)
        all_results.extend([_result_to_dict(r) for r in results[:20]])
    except Exception as e:
        logger.warning("Source ASS search failed for wanted %d: %s", item_id, e, exc_info=True)
        # Continue with other searches - don't fail entire operation

    if not require_ass:
        # Search 3: target_language SRT (Priority 3)
        try:
            results = manager.search(target_query, format_filter=SubtitleFormat.SRT)
            all_results.extend([_result_to_dict(r) for r in results[:20]])
        except Exception as e:
            logger.warning("Target SRT search failed for wanted %d: %s", item_id, e, exc_info=True)
            # Continue with other searches - don't fail entire operation

        # Search 4: source_language SRT (Priority 4)
        try:
            results = manager.search(source_query, format_filter=SubtitleFormat.SRT)
            all_results.extend([_result_to_dict(r) for r in results[:20]])
        except Exception as e:
            logger.warning("Source SRT search failed for wanted %d: %s", item_id, e, exc_info=True)
            # Continue with other searches - don't fail entire operation

    # Deduplicate by (provider, subtitle_id) — four separate searches can return the same result
    # This happens especially when item_lang == source_lang (e.g. both configured as "de")
    seen: set[tuple[str, str]] = set()
    deduped = []
    for r in all_results:
        key = (r["provider"], r["subtitle_id"])
        if key not in seen:
            seen.add(key)
            deduped.append(r)
    all_results = deduped

    # Apply the global release-group tier ranking (best-first ordered list;
    # higher tiers earn a larger bonus). Per-series fansub preferences below
    # stack on top; an excluded group's -999 dominates any tier bonus.
    try:
        from services.release_group_tiers import get_tier_config

        tier_config = get_tier_config()
        if tier_config["tiers"]:
            _apply_release_group_tiers(
                all_results,
                tiers=tier_config["tiers"],
                step=tier_config["step"],
            )
    except Exception as e:
        logger.warning("Release-group tier scoring failed for wanted %d: %s", item_id, e)

    # Apply per-series fansub group preferences (standalone: owner key)
    if series_key:
        from db.repositories.fansub_prefs import FansubPreferenceRepository

        fansub = FansubPreferenceRepository().get_fansub_prefs(
            series_key, item.get("instance_name")
        )
        if fansub:
            _apply_fansub_rules(
                all_results,
                preferred=fansub["preferred_groups"],
                excluded=fansub["excluded_groups"],
                bonus=fansub["bonus"],
            )

    # Sort by priority: target.ass > source.ass > target.srt > source.srt
    all_results.sort(key=lambda r: _get_priority_key(r, item_lang, source_lang))

    # Split into target_results and source_results for API compatibility
    target_results = [r for r in all_results if r["language"] == item_lang]
    source_results = [r for r in all_results if r["language"] == source_lang]

    # Track the search attempt
    update_wanted_search(item_id)

    return {
        "wanted_id": item_id,
        "target_results": target_results,
        "source_results": source_results,
    }


def search_providers_for_item(item_id: int, all_providers: bool = False) -> dict:
    """Search all providers for a wanted item, returning all results for interactive selection.

    Unlike search_wanted_item(), this searches all formats and both target+source
    languages in a single pass, returning a flat result list sorted by score.
    Used by the interactive search modal (arr-style manual search).

    Returns:
        dict: {results, total, item}
    """
    item = get_wanted_item(item_id)
    if not item:
        return {"error": "Item not found", "wanted_id": item_id}
    refusal = wanted_item_path_refusal(item)
    if refusal:
        return {"error": refusal, "wanted_id": item_id}

    manager = get_provider_manager()

    # Search without language restriction so the modal shows all available languages
    query = build_query_from_wanted(item)
    query.languages = []

    # The profile applies here as it does everywhere else — its scoring preset
    # so the scores match what the automatic search computes, and its provider
    # list so the search asks who the profile allows. Those two used to
    # disagree: the preset was applied and the list was not, three lines apart
    # (forgejo #18). ``all_providers`` is the escape hatch that behaviour used
    # to be by default; it exists because a profile that is too narrow is
    # exactly when someone reaches for the manual search, but it is now a
    # choice the operator makes rather than one made for them.
    from wanted_search.process import _load_profile_filters

    _pf = _load_profile_filters(item, item_id)
    query.scoring_preset = _pf.get("scoring_preset", "") or ""
    query.allowed_providers = [] if all_providers else list(_pf.get("enabled_providers") or [])

    all_results = []
    try:
        results = manager.search(query, early_exit=False)
        all_results.extend(results)
    except Exception as e:
        logger.error("Interactive search failed for wanted %d: %s", item_id, e)

    # Deduplicate by (provider_name, subtitle_id)
    seen = set()
    unique_results = []
    for r in all_results:
        key = (r.provider_name, r.subtitle_id)
        if key not in seen:
            seen.add(key)
            unique_results.append(r)

    # Sort: ASS first, then by score descending
    unique_results.sort(key=lambda r: (0 if r.format.value == "ass" else 1, -r.score))

    update_wanted_search(item_id)

    return {
        "results": [_result_to_dict_interactive(r) for r in unique_results],
        "total": len(unique_results),
        "item": {
            "id": item["id"],
            "title": item.get("title", ""),
            "item_type": item.get("item_type", "episode"),
        },
    }
