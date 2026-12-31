"""Item-level scanning logic for wanted subtitle detection.

Handles the per-episode and per-movie scanning that checks for existing
subtitles, embedded streams, upgrade candidates, and forced subtitle
preferences. Used by WantedScanner.
"""

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from ass_probe import MediaChangedError
from ass_utils import (
    get_all_subtitle_streams,
    get_media_streams,
    has_target_language_audio,
    has_target_language_stream,
)
from config import get_settings, map_path
from db.probe_state import (
    PROBE_ANALYZING,
    PROBE_UNANALYZABLE,
    PROBE_VERIFIED,
    REASON_FILE_MISSING,
    REASON_PROBE_FAILED,
    REASON_UNSUPPORTED_CONTAINER,
)
from db.profiles import get_movie_profile, get_series_profile
from db.providers import is_machine_translated
from db.wanted import (
    delete_wanted_for_arr_item,
    get_wanted_for_series,
    set_probe_state_for_path,
    upsert_wanted_item,
)
from services.arr_exclusions import episode_excluded, movie_exclusion, series_exclusion, tag_labels
from services.scheduler.cancellation import abort_requested, current_event
from services.suspect_sidecars import (
    existing_ignoring_suspects,
    note_sparse_sidecar,
    protected_text_sidecar,
)
from translator import (
    detect_existing_target_for_lang,
    find_existing_target_file,
)
from upgrade_scorer import score_existing_subtitle
from utils.context_executor import submit_with_run_label
from utils.path_presence import UNKNOWN, PathPresence, is_gone

logger = logging.getLogger(__name__)

# batch_probe's answer for a probe the media IO gate refused (busy, or the run
# was stopped). Distinct from None — "the probe ran and failed" — because a
# refused probe says nothing about the file, and reading it as "no embedded
# streams" upserted wanted rows with existing_sub="" over correct ones.
PROBE_REFUSED = object()


_PROBEABLE_EXTENSIONS = (".mkv", ".mp4", ".m4v")


def classify_probe(path: str, probe_data, *, probing: bool) -> tuple[str | None, str]:
    """Probe-gate state for a file the scan just looked at.

    ``probing`` is whether the scan probes at all (``use_embedded_subs``); when
    it does not, nothing was evaluated and the row stays unclassified (None).
    Returns ``(state, reason)``; this only labels, it never changes what is
    searched or downloaded.
    """
    if not probing:
        return None, ""
    if not path.lower().endswith(_PROBEABLE_EXTENSIONS):
        return PROBE_UNANALYZABLE, REASON_UNSUPPORTED_CONTAINER
    if probe_data is PROBE_REFUSED:
        return PROBE_ANALYZING, ""
    if not probe_data:
        return PROBE_UNANALYZABLE, REASON_PROBE_FAILED
    return PROBE_VERIFIED, ""


def _mark_missing(paths) -> None:
    """Rows of files the scan cannot find stay, flagged as not analyzable."""
    for path in paths:
        try:
            set_probe_state_for_path(path, PROBE_UNANALYZABLE, REASON_FILE_MISSING)
        except Exception as e:
            logger.warning("Could not flag missing file %s: %s", path, e)


def _note_analyzing(path: str) -> None:
    """A refused probe: label a row nobody classified yet as not analyzed so far."""
    try:
        set_probe_state_for_path(path, PROBE_ANALYZING, only_unclassified=True)
    except Exception as e:
        logger.warning("Could not flag %s as analyzing: %s", path, e)


def _gated_probe(path: str):
    from services.media_io_gate import media_io_gate

    # Every probe holds a gate slot: sizing the pool alone would let two
    # concurrent batches (two webhook scans) run 2x the limit.
    #
    # PROBE_WAIT_S, not the background hour: a probe that cannot get in
    # has a real answer (PROBE_REFUSED, handled below and upsert-safe),
    # while waiting costs the whole scan its tick. Behind a long remux
    # every probe in the batch queues on the same slot, so the hour is
    # not one wait but the scan's entire budget.
    timeout = min(media_io_gate.PROBE_WAIT_S, media_io_gate.default_wait_s())
    with media_io_gate.slot("metadata probe", timeout=timeout):
        return get_media_streams(path, True)


def batch_probe(paths: list[str]) -> dict[str, object]:
    """Run metadata probing on multiple paths in parallel.

    Uses the configured scan_metadata_engine (via get_media_streams) and
    scan_metadata_max_workers from settings.

    Returns dict mapping path -> probe_data, None when the probe failed, or
    ``PROBE_REFUSED`` when the media IO gate did not let it run.
    """
    from services.media_io_gate import MediaGateBusyError, media_io_gate

    max_workers = media_io_gate.cap_workers(getattr(get_settings(), "scan_metadata_max_workers", 4))

    # Multi-episode files share a path. Run one loop per worker rather
    # than building a future and copying the log context for every episode.
    # A stop leaves untouched paths as refused, never as absent.
    results = dict.fromkeys(paths, PROBE_REFUSED)
    todo = iter(results)
    lock = threading.Lock()
    stop = current_event()

    def worker():
        while True:
            with lock:
                path = next(todo, None)
            if path is None:
                return
            try:
                data = _gated_probe(path)
            except (MediaGateBusyError, MediaChangedError) as e:
                logger.debug("probe deferred for %s: %s", path, e)
                data = PROBE_REFUSED
            except Exception as e:
                logger.debug("probe failed for %s: %s", path, e)
                data = None
            with lock:
                results[path] = data
            # Keep cancellation out of the media gate itself. Only stop
            # between complete probes, preserving the run label in workers.
            if stop is not None and stop.is_set():
                return

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        workers = [
            submit_with_run_label(executor, worker) for _ in range(min(max_workers, len(results)))
        ]
        for future in as_completed(workers):
            future.result()
    return results


def _check_language_for_item(
    mapped_path: str,
    target_lang: str,
    probe_data,
    settings,
    *,
    keep_seeking_mt: bool = False,
) -> dict | None:
    """Check a single target language for a media file.

    Returns a dict with upsert fields if the item is wanted, or None if
    the target language is already satisfied.

    ``keep_seeking_mt`` mirrors the governing profile's
    ``mt_keep_seeking_original``. With it on, an ASS that Sublarr translated
    itself does NOT satisfy the language: a machine translation is the last
    resort, never the best available subtitle, so the item stays in play for
    ``services.mt_reseek`` to find a genuine original. Defaults to False so
    every existing caller keeps its current meaning.
    """
    existing = detect_existing_target_for_lang(mapped_path, target_lang, probe_data)
    # A sidecar quarantined as another episode's subtitle must not satisfy
    # the language, or the episode is never searched again.
    existing = existing_ignoring_suspects(mapped_path, target_lang, existing)
    machine_translated = (
        keep_seeking_mt
        and existing in ("ass", "srt")
        and is_machine_translated(mapped_path, target_lang, existing)
    )
    if existing == "ass" and not machine_translated:
        return None
    if (
        existing == "srt"
        and not machine_translated
        and (not settings.upgrade_enabled or protected_text_sidecar(mapped_path, target_lang))
    ):
        return None

    embedded_sub = None
    if probe_data:
        if has_target_language_audio(probe_data, target_lang):
            return None
        embedded_sub = has_target_language_stream(probe_data, target_lang)
        # An embedded track only counts where it adds something: ASS beats an
        # SRT sidecar, an SRT beats nothing. An embedded SRT next to an SRT
        # sidecar used to win anyway — prod 2026-09-24: 2 045 upgrade
        # candidates lost their flag and were "extracted" twice a day without a
        # byte written. Same order as standalone.scanner._check_existing_subtitle.
        # Ask the disk, not ``existing``: detect_existing_target_for_lang
        # already answers "srt" for the embedded track itself.
        #
        # Nothing beats an .ass sidecar, here only our own translation when
        # the profile keeps seeking: the extractor never writes beside one,
        # so an embedded track sent the item into an extraction that closed
        # it unwritten, and every full scan re-added it (prod 2026-11-05,
        # ~1,600 rows a scan) instead of leaving it to mt_reseek. Same rule
        # as the standalone scanner, where a sidecar .ass always wins.
        if existing == "ass":
            pass
        elif embedded_sub == "ass":
            existing = "embedded_ass"
        elif embedded_sub == "srt" and not find_existing_target_file(
            mapped_path, target_lang, "srt"
        ):
            existing = "embedded_srt"

    embedded_langs = []
    if probe_data:
        embedded_langs = get_all_subtitle_streams(probe_data, exclude_language=target_lang)

    existing_sub = existing or ""
    # An embedded target track found above serves the language instead.
    machine_translated = machine_translated and existing_sub in ("ass", "srt")

    is_upgrade = False
    cur_score = 0
    # Our own translation carries no score to beat: any genuine original wins.
    if existing_sub == "srt" and settings.upgrade_enabled and not machine_translated:
        # The file that is actually there — a raw-code .ger.srt counts too,
        # or the item is searched as plain "wanted" and gains a second
        # German subtitle next to it.
        srt_path = find_existing_target_file(mapped_path, target_lang, "srt")
        if srt_path:
            _, cur_score = score_existing_subtitle(srt_path)
            is_upgrade = True

    return {
        "existing_sub": existing_sub,
        "embedded_languages": embedded_langs,
        "upgrade_candidate": is_upgrade,
        "current_score": cur_score,
        "machine_translated": machine_translated,
    }


def _requeue_status(lang_result: dict) -> str:
    """``provisional`` for an episode served by our own translation, else ``wanted``.

    A ``wanted`` row is searched *with* auto-translate and would re-translate the
    file we want to replace; a ``provisional`` row belongs to ``mt_reseek``, which
    looks for a genuine original only. Every scan re-upserts its rows, so this
    has to be decided on every pass, not only on the first — otherwise the next
    scan quietly turns the row back into ``wanted``.
    """
    return "provisional" if lang_result.get("machine_translated") else "wanted"


def _warn_unmapped(title: str, missing: list[tuple[str, str]], total: int) -> None:
    """Say why a title with files in Sonarr/Radarr gets no wanted items.

    A path the *arr reports that is not visible here is skipped, which is right
    for one file mid-import and wrong for all of them: then the mount or the
    path mapping is off, and silence left a fresh install with an empty wanted
    list and no clue (Discord install-help 2026-10-31).
    """
    if not missing:
        return
    remote, local = missing[0]
    logger.warning(
        "%s: %d of %d file(s) the *arr reports are not found here (e.g. %r, looked for %r)"
        " — check the /media mount or Settings → path mapping",
        title,
        len(missing),
        total,
        remote,
        local,
    )


def _wanted_kinds(profile: dict) -> tuple[bool, bool]:
    """(full, forced): which wanted items this profile asks for.

    "Prefer signs & songs" implies the [Forced] item; download_full off is the
    dub watcher who wants the signs track and no dialogue subtitle.
    """
    wants_full = profile.get("download_full", True) is not False
    wants_forced = profile.get("forced_preference") == "separate" or bool(
        profile.get("prefer_signs")
    )
    return wants_full, wants_forced


def _drop_pending(unwanted: dict[str, set]) -> None:
    """Remove wanted rows of a kind the profile no longer asks for.

    ``unwanted`` maps "full"/"forced" to the (file_path, language) pairs a scan
    found unwanted; one query per kind, not one per file.
    """
    from db.wanted import delete_wanted_items_by_ids, get_wanted_ids_of_kind

    ids = []
    for subtitle_type, pairs in unwanted.items():
        if pairs:
            rows = get_wanted_ids_of_kind([path for path, _ in pairs], subtitle_type)
            ids.extend(row_id for row_id, path, lang in rows if (path, lang) in pairs)
    if ids:
        delete_wanted_items_by_ids(ids)


def _drop_other_languages(file_paths, target_languages) -> None:
    """Remove waiting rows of these files whose language the profile dropped (#234).

    The scans only visit the profile's current languages, so a row for a
    language removed from the profile was never touched again and kept being
    searched. Rows with a result or history stay (see
    ``get_pending_ids_by_language``); an empty language list removes nothing.
    Never raises.
    """
    keep = {lang.lower() for lang in target_languages or () if lang}
    if not keep or not file_paths:
        return
    from db.wanted import delete_wanted_items_by_ids, get_pending_ids_by_language

    try:
        ids = [
            row_id
            for row_id, _path, lang in get_pending_ids_by_language(list(file_paths))
            if lang and lang.lower() not in keep
        ]
        if ids:
            logger.info(
                "Wanted scan: dropping %d items for languages no longer in the profile",
                len(ids),
            )
            delete_wanted_items_by_ids(ids)
    except Exception:  # a cleanup must never fail the scan that called it
        logger.warning("Wanted scan: dropped-language cleanup failed", exc_info=True)


def scan_radarr_movie(
    radarr,
    movie,
    settings,
    instance_name=None,
    *,
    auto_extract_fn=None,
):
    """Scan a single Radarr movie. Returns (added, updated, scanned_paths)."""
    added = 0
    updated = 0
    scanned_paths = set()

    if not movie.get("hasFile"):
        return added, updated, scanned_paths

    movie_id = movie.get("id")
    movie_title = movie.get("title", f"Movie {movie_id}")
    reason = movie_exclusion(
        movie, tag_labels(radarr, getattr(settings, "radarr_exclude_tags", "")), settings
    )
    if reason:
        removed = delete_wanted_for_arr_item(
            instance_name=instance_name or "", radarr_movie_id=movie_id
        )
        logger.info(
            "Wanted scan: skipping %s (%s), %d row(s) removed", movie_title, reason, removed
        )
        return added, updated, scanned_paths

    file_path = None
    movie_file = movie.get("movieFile")
    if movie_file and movie_file.get("path"):
        file_path = movie_file["path"]
    else:
        file_id = movie.get("movieFileId")
        if file_id and file_id != 0:
            file_info = radarr.get_movie_file(file_id)
            if file_info:
                file_path = file_info.get("path")

    if not file_path:
        return added, updated, scanned_paths

    mapped_path = map_path(file_path)
    if not os.path.exists(mapped_path):
        _warn_unmapped(movie_title, [(file_path, mapped_path)], 1)
        if not is_gone(mapped_path):
            # Out of reach (share offline), not deleted: its rows count as seen.
            scanned_paths.add(mapped_path)
            _mark_missing([mapped_path])
        return added, updated, scanned_paths

    scanned_paths.add(mapped_path)

    profile = get_movie_profile(movie_id, instance_name)
    target_languages = profile.get("target_languages", [settings.target_language])
    target_language_names = profile.get("target_language_names", [settings.target_language_name])
    keep_seeking_mt = bool(profile.get("mt_keep_seeking_original"))

    probe_data = None
    if settings.use_embedded_subs and mapped_path.lower().endswith((".mkv", ".mp4", ".m4v")):
        from services.media_io_gate import MediaGateBusyError

        try:
            probe_data = _gated_probe(mapped_path)
        except (MediaGateBusyError, MediaChangedError) as e:
            logger.debug("Wanted scan: movie probe deferred for %s: %s", mapped_path, e)
            if not abort_requested():
                _note_analyzing(mapped_path)
            return added, updated, scanned_paths
        except Exception as e:
            logger.debug("ffprobe failed for %s: %s", mapped_path, e)
        if abort_requested():
            return added, updated, scanned_paths
    probe_state, probe_reason = classify_probe(
        mapped_path, probe_data, probing=bool(settings.use_embedded_subs)
    )

    wants_full, wants_forced = _wanted_kinds(profile)
    unwanted: dict[str, set] = {"full": set(), "forced": set()}

    for target_lang, _target_name in zip(target_languages, target_language_names):
        title = movie_title
        if len(target_languages) > 1:
            title = f"{title} [{target_lang.upper()}]"

        if wants_full:
            lang_result = _check_language_for_item(
                mapped_path, target_lang, probe_data, settings, keep_seeking_mt=keep_seeking_mt
            )
        else:
            unwanted["full"].add((mapped_path, target_lang))
            lang_result = None

        if lang_result is not None:
            item_id, was_updated = upsert_wanted_item(
                item_type="movie",
                file_path=mapped_path,
                title=title,
                existing_sub=lang_result["existing_sub"],
                missing_languages=[target_lang],
                radarr_movie_id=movie_id,
                upgrade_candidate=lang_result["upgrade_candidate"],
                current_score=lang_result["current_score"],
                target_language=target_lang,
                instance_name=instance_name or "",
                subtitle_type="full",
                embedded_languages=lang_result["embedded_languages"],
                status=_requeue_status(lang_result),
                probe_state=probe_state,
                probe_reason=probe_reason,
            )
            note_sparse_sidecar(mapped_path, target_lang)
            if was_updated:
                updated += 1
            else:
                added += 1
                if (
                    lang_result["existing_sub"] in ("embedded_ass", "embedded_srt")
                    and auto_extract_fn
                ):
                    auto_extract_fn(item_id, mapped_path)

        # Forced subtitle handling: independent of the full subtitle. A
        # library with English subs already present still needs its signs.
        if not wants_forced:
            unwanted["forced"].add((mapped_path, target_lang))
        else:
            existing_forced = detect_existing_target_for_lang(
                mapped_path, target_lang, probe_data, subtitle_type="forced"
            )
            if existing_forced is None:
                forced_title = f"{title} [Forced]"
                _, forced_was_updated = upsert_wanted_item(
                    item_type="movie",
                    file_path=mapped_path,
                    title=forced_title,
                    existing_sub="",
                    missing_languages=[target_lang],
                    radarr_movie_id=movie_id,
                    upgrade_candidate=False,
                    current_score=0,
                    target_language=target_lang,
                    instance_name=instance_name or "",
                    subtitle_type="forced",
                    probe_state=probe_state,
                    probe_reason=probe_reason,
                )
                if forced_was_updated:
                    updated += 1
                else:
                    added += 1

    _drop_pending(unwanted)
    _drop_other_languages(scanned_paths, target_languages)
    return added, updated, scanned_paths


def scan_sonarr_series(
    sonarr,
    series_id,
    settings,
    series_info=None,
    instance_name=None,
    *,
    auto_extract_fn=None,
):
    """Scan a single series. Returns (added, updated, scanned_paths)."""
    if not series_info:
        series_info = sonarr.get_series_by_id(series_id) or {}

    series_title = series_info.get("title", f"Series {series_id}")
    reason = series_exclusion(
        series_info, tag_labels(sonarr, getattr(settings, "sonarr_exclude_tags", "")), settings
    )
    if reason:
        # Deleted here, not left to the full scan's cleanup: excluding a large
        # part of the library trips the cleanup fuse, which then prunes
        # nothing (RC 1.22.0-rc.1). The exclusion is the user's decision.
        removed = delete_wanted_for_arr_item(
            instance_name=instance_name or "", sonarr_series_id=series_id
        )
        logger.info(
            "Wanted scan: skipping %s (%s), %d row(s) removed", series_title, reason, removed
        )
        return 0, 0, set()
    episodes = sonarr.list_episodes(series_id)
    if not isinstance(episodes, list):
        # Sonarr did not answer. The series' rows count as seen: an empty
        # path set would let the full scan's cleanup prune all of them, and
        # one series never trips the fuse.
        logger.warning(
            "Wanted scan: Sonarr did not list the episodes of %s — keeping its rows",
            series_title,
        )
        return (
            0,
            0,
            {
                row["file_path"]
                for row in get_wanted_for_series(series_id, instance_name=instance_name or None)
            },
        )
    if not episodes:
        return 0, 0, set()

    profile = get_series_profile(series_id, instance_name)
    target_languages = profile.get("target_languages", [settings.target_language])
    target_language_names = profile.get("target_language_names", [settings.target_language_name])
    keep_seeking_mt = bool(profile.get("mt_keep_seeking_original"))

    added = 0
    updated = 0
    scanned_paths = set()

    presence = PathPresence()
    # Collect episode file paths for batch ffprobe
    episode_data = []
    missing: list[tuple[str, str]] = []
    excluded_episode_ids = []
    for ep in episodes:
        if not ep.get("hasFile"):
            continue
        if episode_excluded(ep, settings):
            excluded_episode_ids.append(ep.get("id"))
            continue

        episode_id = ep.get("id")
        file_path = None

        ep_file = ep.get("episodeFile")
        if ep_file and ep_file.get("path"):
            file_path = ep_file["path"]
        else:
            file_path = sonarr.get_episode_file_path(episode_id)

        if not file_path:
            continue

        mapped_path = map_path(file_path)
        if not os.path.exists(mapped_path):
            missing.append((file_path, mapped_path))
            if presence.state(mapped_path) == UNKNOWN:
                # Out of reach (share offline), not deleted: the full scan's
                # cleanup must not prune its rows for missing from this pass.
                scanned_paths.add(mapped_path)
                _mark_missing([mapped_path])
            continue

        episode_data.append((ep, mapped_path))

    if excluded_episode_ids:
        delete_wanted_for_arr_item(
            instance_name=instance_name or "", sonarr_episode_ids=excluded_episode_ids
        )

    _warn_unmapped(series_title, missing, len(missing) + len(episode_data))

    # Batch ffprobe
    probe_results = {}
    if settings.use_embedded_subs and episode_data:
        probeable = [mp for _, mp in episode_data if mp.lower().endswith((".mkv", ".mp4", ".m4v"))]
        if probeable:
            probe_results = batch_probe(probeable)

    if abort_requested():
        # Stopped while probing: results may be partial or refused. Upsert
        # nothing; the paths still count as seen, and an aborted scan prunes
        # nothing anyway (wanted_scanner_core).
        scanned_paths.update(mp for _, mp in episode_data)
        logger.info("Wanted scan: %s — stopping as asked before upserting", series_title)
        return added, updated, scanned_paths

    wants_full, wants_forced = _wanted_kinds(profile)
    unwanted: dict[str, set] = {"full": set(), "forced": set()}

    for ep, mapped_path in episode_data:
        scanned_paths.add(mapped_path)

        episode_id = ep.get("id")
        season_num = ep.get("seasonNumber", 0)
        episode_num = ep.get("episodeNumber", 0)
        season_episode = f"S{season_num:02d}E{episode_num:02d}"

        probe_data = probe_results.get(mapped_path)
        if probe_data is PROBE_REFUSED:
            # Skip this pass rather than record "no embedded streams".
            logger.debug("Wanted scan: %s not probed (media gate busy), skipped", mapped_path)
            # Only a row nobody has classified yet; a known state stays.
            _note_analyzing(mapped_path)
            continue
        probe_state, probe_reason = classify_probe(
            mapped_path, probe_data, probing=bool(settings.use_embedded_subs)
        )

        for target_lang, _target_name in zip(target_languages, target_language_names):
            title = f"{series_title} — {season_episode}"
            if len(target_languages) > 1:
                title = f"{title} [{target_lang.upper()}]"

            if wants_full:
                lang_result = _check_language_for_item(
                    mapped_path, target_lang, probe_data, settings, keep_seeking_mt=keep_seeking_mt
                )
            else:
                unwanted["full"].add((mapped_path, target_lang))
                lang_result = None

            if lang_result is not None:
                item_id, was_updated = upsert_wanted_item(
                    item_type="episode",
                    file_path=mapped_path,
                    title=title,
                    season_episode=season_episode,
                    existing_sub=lang_result["existing_sub"],
                    missing_languages=[target_lang],
                    sonarr_series_id=series_id,
                    sonarr_episode_id=episode_id,
                    upgrade_candidate=lang_result["upgrade_candidate"],
                    current_score=lang_result["current_score"],
                    target_language=target_lang,
                    instance_name=instance_name or "",
                    subtitle_type="full",
                    embedded_languages=lang_result["embedded_languages"],
                    status=_requeue_status(lang_result),
                    probe_state=probe_state,
                    probe_reason=probe_reason,
                )
                note_sparse_sidecar(mapped_path, target_lang)
                if was_updated:
                    updated += 1
                else:
                    added += 1
                    if (
                        lang_result["existing_sub"] in ("embedded_ass", "embedded_srt")
                        and auto_extract_fn
                    ):
                        auto_extract_fn(item_id, mapped_path)

            # Forced subtitle handling: independent of the full subtitle. A
            # library with English subs already present still needs its signs.
            if not wants_forced:
                unwanted["forced"].add((mapped_path, target_lang))
            else:
                existing_forced = detect_existing_target_for_lang(
                    mapped_path, target_lang, probe_data, subtitle_type="forced"
                )
                if existing_forced is None:
                    forced_title = f"{title} [Forced]"
                    _, forced_was_updated = upsert_wanted_item(
                        item_type="episode",
                        file_path=mapped_path,
                        title=forced_title,
                        season_episode=season_episode,
                        existing_sub="",
                        missing_languages=[target_lang],
                        sonarr_series_id=series_id,
                        sonarr_episode_id=episode_id,
                        upgrade_candidate=False,
                        current_score=0,
                        target_language=target_lang,
                        instance_name=instance_name or "",
                        subtitle_type="forced",
                        probe_state=probe_state,
                        probe_reason=probe_reason,
                    )
                    if forced_was_updated:
                        updated += 1
                    else:
                        added += 1

    _drop_pending(unwanted)
    _drop_other_languages(scanned_paths, target_languages)
    return added, updated, scanned_paths
