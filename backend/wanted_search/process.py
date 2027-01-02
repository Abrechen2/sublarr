"""Wanted search processing — item processing, downloading, and result helpers."""

import contextlib
import copy
import logging
import os

import decision_log
import provider_reach
from config import get_settings
from config_language_data import language_name
from db.jobs import create_job, record_stat, update_job
from db.library import record_upgrade
from db.providers import record_subtitle_download
from db.wanted import (
    delete_wanted_item,
    get_wanted_item,
    update_existing_sub,
    update_wanted_status,
)
from error_handler import DuplicateSubtitleError
from providers import get_provider_manager
from providers.base import SubtitleFormat
from services.media_ids import movie_key_for_item, series_key_for_item
from services.profile_service import normalize_source_tag
from services.scheduler.cancellation import abort_requested
from translator.errors import TranslationAbortedError
from upgrade_scorer import should_upgrade
from wanted_search.dubtitle_verify import verify_dubtitle_on_keep
from wanted_search.metadata import build_query_from_wanted
from wanted_search.post_processor import (
    _process_forced_wanted_item,
    _try_auto_sync,
    download_specific_for_item,  # noqa: F401 — re-exported for callers
)

logger = logging.getLogger(__name__)


def _item_source_language(item: dict, settings) -> str:
    """The source language this item translates from (#80).

    The governing profile's ``source_language``, else the global one — the
    same direction Step 5 and the extraction hand-off use. A profile that
    cannot be read falls back to the global source with a warning.
    """
    try:
        from services.mt_provisional import _resolve_profile_for_item

        profile = _resolve_profile_for_item(item) or {}
    except Exception as exc:  # noqa: BLE001 — the global source is a safe default
        logger.warning(
            "Wanted %s: cannot read the profile source language (%s) — using the global one",
            item.get("id"),
            exc,
        )
        profile = {}
    global_source = getattr(settings, "source_language", "") or ""
    raw = profile.get("source_language") or ""
    # The code becomes part of a file name (Steps 2/4); anything that is not
    # a plain language tag falls back to the global source.
    code = normalize_source_tag(raw) or ""
    if raw and not code:
        logger.warning("Wanted %s: ignoring invalid profile source %r", item.get("id"), raw)
    return code or global_source


def _ctx_source_language(ctx: dict) -> str:
    """The item's source language from ctx, else the global one."""
    return ctx.get("source_language") or getattr(ctx["settings"], "source_language", "") or ""


def _source_equals_target(item_lang: str | None, source_language: str | None) -> bool:
    """True when the item's target language IS its source language.

    The source-download-and-translate steps (2 and 4) exist to bridge a
    language gap; when there is no gap they would download a subtitle in the
    target language and push it through the LLM as a "translation" onto
    itself.
    """
    from config_language_data import normalize_language_code

    source = normalize_language_code(source_language or "")
    target = normalize_language_code(item_lang or "")
    return bool(source) and source == target


# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------


def _load_profile_filters(item: dict, item_id: int) -> dict:
    """Resolve the effective language profile filters for a wanted item."""
    from db.models.core import LanguageProfile, MovieLanguageProfile, SeriesLanguageProfile
    from extensions import db as _db
    from services.standalone_owner_keys import get_row
    from wanted_search.profile_filters import load_profile_filters

    _profile_obj = None
    try:
        # Sonarr/Radarr ids, or the owner key (negated id) of a standalone title.
        _series_key = series_key_for_item(item)
        _movie_key = movie_key_for_item(item)
        _instance = (
            item.get("instance_name")
            if isinstance(item, dict)
            else getattr(item, "instance_name", None)
        ) or None
        if _series_key is not None:
            _slp = get_row(SeriesLanguageProfile, _series_key, _instance)
            if _slp:
                _profile_obj = _db.session.get(LanguageProfile, _slp.profile_id)
        elif _movie_key is not None:
            _mlp = get_row(MovieLanguageProfile, _movie_key, _instance)
            if _mlp:
                _profile_obj = _db.session.get(LanguageProfile, _mlp.profile_id)
        if _profile_obj is None:
            # Unassigned titles use the default profile, as the scanner does
            # (get_series_profile / get_movie_profile): its provider list,
            # filters and signs & songs preference apply to their search too.
            _profile_obj = _db.session.execute(
                _db.select(LanguageProfile).where(LanguageProfile.is_default == 1)
            ).scalar_one_or_none()
    except Exception as _pe:
        logger.debug("Could not load language profile for wanted %d: %s", item_id, _pe)
    return load_profile_filters(_profile_obj)


def _check_profile_cutoff_and_audio(
    item: dict, item_id: int, item_lang: str, _pf: dict
) -> dict | None:
    """Apply cutoff_language and audio_exclude profile gates. Returns skip-dict or None."""
    if item.get("subtitle_type") == "forced":
        # Both gates are about the dialogue subtitle. A [Forced] item is wanted
        # exactly when the audio is already the target language (the dub).
        return None
    _cutoff = _pf["cutoff_language"]
    if _cutoff:
        from translator import get_output_path_for_lang

        for _ext in ("ass", "srt", "vtt"):
            _cutoff_path = get_output_path_for_lang(item["file_path"], _ext, _cutoff)
            if _cutoff_path and os.path.exists(_cutoff_path):
                logger.info(
                    "Wanted %d: cutoff language '%s' already present at %s, skipping",
                    item_id,
                    _cutoff,
                    _cutoff_path,
                )
                delete_wanted_item(item_id)
                return {
                    "wanted_id": item_id,
                    "status": "skipped",
                    "reason": f"cutoff language '{_cutoff}' already present",
                }

    _audio_exclude = _pf["audio_exclude_languages"]
    if _audio_exclude and item_lang in _audio_exclude:
        try:
            from ass_utils import has_target_language_audio, run_ffprobe

            _ffprobe_data = run_ffprobe(item["file_path"])
            if has_target_language_audio(_ffprobe_data, item_lang):
                logger.info(
                    "Wanted %d: audio already in '%s', skipping (audio_exclude)",
                    item_id,
                    item_lang,
                )
                delete_wanted_item(item_id)
                return {
                    "wanted_id": item_id,
                    "status": "skipped",
                    "reason": f"audio already in '{item_lang}'",
                }
        except Exception as _ae:
            logger.debug("Audio-exclude check failed (non-fatal): %s", _ae)
    return None


def _check_existing_sidecar(item: dict, item_id: int, item_lang: str, settings) -> dict | None:
    """Short-circuit when the target-language sidecar already exists on disk."""
    try:
        from services.suspect_sidecars import existing_ignoring_suspects
        from translator import detect_existing_target_for_lang

        # A [Forced] item waits for the .forced file; the full subtitle next to
        # it must not mark it done before it ever searched.
        subtitle_type = item.get("subtitle_type") or "full"
        _existing = detect_existing_target_for_lang(
            item["file_path"], item_lang, probe_data=None, subtitle_type=subtitle_type
        )
        if subtitle_type == "full":
            # A quarantined (suspect) sidecar is what this search is to replace.
            _existing = existing_ignoring_suspects(item["file_path"], item_lang, _existing)
        if _existing != "ass":
            from services.studio_export import wanted_export

            _existing = wanted_export(item["file_path"], item_lang, subtitle_type) or _existing
    except Exception as _dex:
        logger.debug("existing-sidecar probe failed (non-fatal): %s", _dex)
        _existing = None
    from services.suspect_sidecars import protected_text_sidecar

    if _existing == "ass" or (
        _existing == "srt"
        and (
            not settings.upgrade_enabled
            or (subtitle_type == "full" and protected_text_sidecar(item["file_path"], item_lang))
        )
    ):
        logger.info(
            "Wanted %d: target lang %s already satisfied by .%s sidecar, skipping provider search",
            item_id,
            item_lang,
            _existing,
        )
        update_existing_sub(item_id, _existing)
        update_wanted_status(item_id, "extracted")
        return {
            "wanted_id": item_id,
            "status": "skipped",
            "reason": f"target '{item_lang}' already on disk as .{_existing}",
        }
    return None


def _check_max_search_attempts(item: dict, item_id: int, settings) -> dict | None:
    """Park an item at the attempt cap that carries no retry marker in slow-mode.

    Items already in rotation past the cap (slow-mode, or retrying a transient
    fault) are searched — gating them here too meant a slow-mode item whose
    30-day window elapsed was booked another miss without any provider being
    asked (prod 2026-09-25: 105 of 107 items at search_count=4). search_count
    may be NULL for pre-migration rows, hence the ``or 0``.
    """
    from services.wanted_search_filters import RETRYING_KINDS

    search_count = item.get("search_count") or 0
    if (
        search_count >= settings.wanted_max_search_attempts
        and item.get("failure_kind") not in RETRYING_KINDS
    ):
        from services.wanted_search_runner import record_search_outcome

        record_search_outcome(item_id, kind="no_result")
        return {
            "wanted_id": item_id,
            "status": "skipped",
            "reason": "slow-mode (max attempts reached, retry in 30 days)",
        }
    return None


# ---------------------------------------------------------------------------
# Dub-mismatch flagging (best-effort, never raises)
# ---------------------------------------------------------------------------


def _flag_dub_mismatch(saved_path: str) -> None:
    """Log a warning when audio verification identifies a likely dub mismatch.

    Best-effort: the subtitle has already been saved and is kept regardless.
    This function only records the observation so it shows up in logs.
    """
    logger.warning(
        "dub_audio_mismatch: %s kept but flagged as a likely dub mismatch by audio verification",
        saved_path,
    )


# ---------------------------------------------------------------------------
# Step 1: target-language ASS direct download
# ---------------------------------------------------------------------------


def _delivered_format(result) -> SubtitleFormat:
    """The format of the downloaded content, not the one the provider declared.

    A result declared ASS that holds SRT would otherwise be saved over the
    very SRT it was meant to upgrade.
    """
    from providers.format_validator import detect_format_from_content

    detected = detect_format_from_content(result.content)
    return detected if detected != SubtitleFormat.UNKNOWN else result.format


def _dialogue_drop_reason(existing_path: str, new_content: bytes | None) -> str | None:
    """Why replacing ``existing_path`` with ``new_content`` loses dialogue. Never raises."""
    if not new_content:
        return None
    try:
        with open(existing_path, "rb") as fh:
            old_content = fh.read()
        from subtitle_dialogue import dialogue_drop

        return dialogue_drop(old_content, new_content)
    except Exception as exc:  # noqa: BLE001 — a check that cannot run must not block
        logger.debug("Dialogue comparison skipped for %s: %s", existing_path, exc)
        return None


def _upgrade_rejected(item_id: int, reason: str) -> dict:
    """End a rejected upgrade with a backoff, like every other miss.

    Returning without one left ``retry_after`` untouched, so the item was
    re-picked with a full provider fan-out on every tick.
    """
    from services.wanted_search_runner import record_search_outcome

    logger.info("Wanted %d: Upgrade rejected — %s", item_id, reason)
    update_wanted_status(item_id, "wanted")
    record_search_outcome(item_id, kind="no_result")
    return {"wanted_id": item_id, "status": "skipped", "reason": reason}


def _is_target_ass(ctx: dict, path: str) -> bool:
    """Whether ``path`` is the target-language ASS sidecar of this item."""
    from translator import find_existing_target_file

    target_ass = find_existing_target_file(ctx["file_path"], ctx["item_lang"], "ass")
    return bool(target_ass) and _same_file(target_ass, path)


def _same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _retirable_srt(path: str, video: str, language: str) -> tuple[str, str] | None:
    """``(path, sha256)`` when an upgrade may remove this SRT, None when it must stay.

    Raises ``OSError`` when the file cannot be read.
    """
    from services.sidecar_lookup import is_exact_language
    from subtitle_filename import parse_sidecar_of
    from utils.file_revision import file_sha256

    if os.path.islink(path):
        return None
    parsed = parse_sidecar_of(path, os.path.splitext(os.path.basename(video))[0])
    if parsed is None or not is_exact_language(parsed.language, language):
        return None
    return path, file_sha256(path)


def _retire_replaced_srt(ctx: dict, result, approved: tuple[str, str], keep: str) -> bool:
    """Retire only the SRT approved before saving its ASS successor.

    A new alias can take precedence during a download. Never resolve the
    language again to decide which SRT to delete. Verify both the backup and
    the active bytes against the original decision, even with a full bak slot.
    """
    from services.subtitle_versions import backup_before_change
    from utils.atomic_write import remove_exact
    from utils.file_revision import regular_stat, require_content

    item_id = ctx["item_id"]
    file_path = ctx["file_path"]
    old_srt, digest = approved
    if _same_file(old_srt, keep) or os.path.splitext(keep)[1].lower() != ".ass":
        return False
    try:
        require_content(old_srt, digest)
        backup = backup_before_change(old_srt)
        if not backup:
            return False
        require_content(backup, digest)
        if not regular_stat(keep).st_size:
            return False
        remove_exact(old_srt, digest)
    except OSError as exc:
        # Keep the download even if the previous subtitle cannot be retired.
        logger.warning("Wanted %d: could not retire old SRT %s: %s", item_id, old_srt, exc)
        return False
    logger.info("Wanted %d: Removed old SRT: %s", item_id, old_srt)
    try:
        from db.quality import clear_user_modified

        clear_user_modified(old_srt)
    except Exception:  # noqa: BLE001 — marker cleanup must not fail the upgrade
        logger.debug("Could not clear user-modified marker for %s", old_srt)
    record_upgrade(
        file_path=file_path,
        old_format="srt",
        old_score=ctx["current_score"],
        new_format="ass",
        new_score=result.score,
        provider_name=result.provider_name,
        upgrade_reason=f"SRT->ASS via {result.provider_name}",
    )
    return True


def _try_target_ass_direct(ctx: dict) -> dict | None:
    """Step 1: search providers directly for a target-language ASS subtitle.

    Mutates ``ctx['ass_had_results']`` when providers returned ASS content
    (used later to decide whether SRT steps can be skipped). Returns an
    outcome dict when the wanted item is satisfied or explicitly skipped.
    Returns ``None`` to fall through to the next step.
    """
    item = ctx["item"]
    item_id = ctx["item_id"]
    item_lang = ctx["item_lang"]
    settings = ctx["settings"]
    manager = ctx["manager"]
    query = ctx["query"]
    _pf = ctx["_pf"]
    file_path = ctx["file_path"]
    is_upgrade = ctx["is_upgrade"]
    current_score = ctx["current_score"]

    decision_log.set_step("target_ass_direct")
    try:
        result = manager.search_and_download_best(
            query,
            format_filter=SubtitleFormat.ASS,
            min_score=ctx.get("min_target_score", 0),
            must_contain=_pf["must_contain"] or None,
            must_not_contain=_pf["must_not_contain"] or None,
        )
        if not (result and result.content):
            return None

        actual_format = _delivered_format(result)
        if is_upgrade and actual_format != SubtitleFormat.ASS:
            # OpenSubtitles results carry no format until downloaded, and the
            # ASS step lets UNKNOWN through. Judging such a download as "ass"
            # replaced real SRTs with other SRTs on every scan (prod 1.14.5:
            # 783 "upgrades" in four days, 730 to a lower score).
            logger.info(
                "Wanted %d: Upgrade skipped — %s delivered %s, not ASS",
                item_id,
                result.provider_name,
                actual_format.value,
            )
            return None

        ctx["ass_had_results"] = True
        new_score = result.score

        if ctx.get("dry_run"):
            from translator import get_output_path_for_lang

            return {
                "wanted_id": item_id,
                "status": "found",
                "dry_run": True,
                "output_path": get_output_path_for_lang(file_path, "ass", item_lang),
                "provider": result.provider_name,
                "score": new_score,
                "format": "ass",
            }

        # Bind the actual path and bytes before any approval checks. A zero
        # score does not make an existing file safe to discard. A regional or
        # script variant (.zh-hant for zh) and a link have to be beaten as well,
        # but only an exact alias of the language is retired afterwards.
        existing_srt = None
        if is_upgrade:
            from translator import find_existing_target_file

            existing_srt = find_existing_target_file(file_path, item_lang, "srt")

        approved_srt = None
        if existing_srt:
            try:
                approved_srt = _retirable_srt(existing_srt, file_path, item_lang)
            except OSError:
                return _upgrade_rejected(item_id, "existing SRT could not be verified")
            if getattr(settings, "upgrade_protect_user_modified", True):
                from db.quality import is_user_modified

                if is_user_modified(existing_srt):
                    reason = "existing subtitle was hand-edited (user-modified guard)"
                    return _upgrade_rejected(item_id, reason)
            do_upgrade, reason = should_upgrade(
                "srt",
                current_score,
                "ass",
                new_score,
                upgrade_prefer_ass=settings.upgrade_prefer_ass,
                upgrade_min_score_delta=settings.upgrade_min_score_delta,
                upgrade_window_days=settings.upgrade_window_days,
                existing_file_path=existing_srt,
            )
            if do_upgrade:
                # The format rule approves SRT->ASS unseen; a signs track would
                # pass it and retire the dialogue (prod 2026-11: 405 cues -> 7).
                drop = _dialogue_drop_reason(existing_srt, result.content)
                if drop:
                    do_upgrade, reason = False, drop
            decision_log.upgrade_decision(do_upgrade, reason, current_score, new_score)
            if not do_upgrade:
                return _upgrade_rejected(item_id, reason)
            logger.info("Wanted %d: Upgrade approved — %s", item_id, reason)

        from translator import get_output_path_for_lang

        output_path = get_output_path_for_lang(file_path, "ass", item_lang)

        # Resolve upgraded_from_id for upgrade chain audit trail
        _upgraded_from_id: int | None = None
        if approved_srt:
            try:
                from db.providers import get_latest_download_id

                _upgraded_from_id = get_latest_download_id(file_path, item_lang)
            except Exception as _uid_err:
                logger.debug("Could not resolve upgraded_from_id: %s", _uid_err)

        try:
            # save_subtitle MAY rewrite the extension when the actual format
            # differs from output_path's extension (e.g. asked for .ass but
            # content detection determined SRT). Always use the returned
            # path for downstream operations — the input is a hint only.
            saved_path = manager.save_subtitle(
                result,
                output_path,
                series_id=series_key_for_item(item),
                movie_id=movie_key_for_item(item),
                instance_name=item.get("instance_name"),
            )
            upgraded = approved_srt is not None and _retire_replaced_srt(
                ctx, result, approved_srt, keep=saved_path
            )
            record_subtitle_download(
                result.provider_name,
                result.subtitle_id,
                item_lang,
                result.format.value if result.format.value != "unknown" else "ass",
                file_path,
                result.score,
                upgraded_from_id=_upgraded_from_id if upgraded else None,
                score_breakdown=result.score_breakdown,
            )
            logger.info(
                "Wanted %d: Provider %s delivered target %s directly",
                item_id,
                result.provider_name,
                actual_format.value.upper(),
            )
            from nfo_export import maybe_write_nfo

            maybe_write_nfo(
                saved_path,
                {
                    "provider": result.provider_name,
                    "source_language": getattr(result, "language", ""),
                    "target_language": item_lang,
                    "score": result.score,
                },
            )
            if not verify_dubtitle_on_keep(saved_path, file_path, settings):
                _flag_dub_mismatch(saved_path)
            _try_auto_sync(
                saved_path,
                file_path,
                settings,
                item_id=item_id,
                target_language=item_lang,
                item=item,
            )
            delete_wanted_item(item_id)
            return {
                "wanted_id": item_id,
                "status": "found",
                "output_path": saved_path,
                "provider": result.provider_name,
                "upgraded": upgraded,
            }
        except DuplicateSubtitleError as dup_err:
            logger.info(
                "Wanted %d: Duplicate subtitle skipped, already at %s",
                item_id,
                dup_err.existing_path,
            )
            if is_upgrade:
                if not _is_target_ass(ctx, dup_err.existing_path):
                    # The duplicate is some other sidecar (another language,
                    # a forced track) — the item has no better subtitle yet.
                    return _upgrade_rejected(
                        item_id,
                        f"download duplicates {os.path.basename(dup_err.existing_path)}, "
                        "not a target-language ASS",
                    )
                if approved_srt:
                    _retire_replaced_srt(ctx, result, approved_srt, keep=dup_err.existing_path)
            delete_wanted_item(item_id)
            return {
                "wanted_id": item_id,
                "status": "duplicate_skipped",
                "output_path": dup_err.existing_path,
                "provider": result.provider_name,
                "upgraded": False,
            }
        except (OSError, RuntimeError) as save_error:
            logger.error(
                "Wanted %d: Failed to save subtitle from %s: %s",
                item_id,
                result.provider_name,
                save_error,
            )
            # Fall through to next step
    except Exception as e:
        logger.warning("Wanted %d: Direct target ASS search failed: %s", item_id, e, exc_info=True)
    return None


def _defer_source_translation(ctx: dict, source_path: str, fmt: str) -> dict | None:
    """Hand a freshly downloaded source subtitle to the automation drain.

    Steps 2 and 4 are "download a source-language subtitle, then push it
    through the LLM". Only the first half is what a search job is for. The
    second half is minutes long and uninterruptible, and running it on the
    search thread is what made the scheduled tick unstoppable: prod 2026-09-06
    tick 30ef4d64 finished its provider work in ~90s and then spent 49 minutes
    in `translator.*`, overran its 1800s timeout and could not honour the stop
    request that followed.

    So the search keeps the download and queues the translation, exactly as
    the bulk sidecar phase already does. `file_path` is the media file, not
    the sidecar: `translate_file` rediscovers the sidecar itself (Case C2b),
    which is why the download has to stay.

    Returns a terminal result when the row was queued, or ``None`` to let the
    caller translate inline. ``None`` is the safe direction — a failed enqueue
    must never cost the item its route to a subtitle.
    """
    if not ctx.get("defer_translation"):
        return None

    item_id = ctx["item_id"]
    settings = ctx["settings"]
    file_path = ctx["file_path"]

    target_lang = ctx.get("item_lang") or getattr(settings, "target_language", "")
    if not target_lang:
        logger.warning(
            "Wanted %d: no target language to queue a %s translation with — translating inline",
            item_id,
            fmt,
        )
        return None

    try:
        from db.models.core import SubtitleAutomationQueueEntry
        from db.repositories.subtitle_automation_queue import (
            SubtitleAutomationQueueRepository,
        )

        queued = SubtitleAutomationQueueRepository().enqueue(
            only_new=True,
            wanted_item_id=item_id,
            file_path=file_path,
            target_language=target_lang,
            task_type=SubtitleAutomationQueueEntry.TASK_SIDECAR_TRANSLATE,
            source_language=_ctx_source_language(ctx) or None,
            source_path=source_path,
        )
    except Exception as exc:  # noqa: BLE001 — a queue fault must not lose the item
        logger.warning(
            "Wanted %d: could not queue the %s translation (%s) — translating inline",
            item_id,
            fmt,
            exc,
        )
        return None

    # Bookkeeping is not optional on an early exit. `process_wanted_item` set
    # this row to 'searching'; leaving it there hides it from every future run.
    # Step 5's gate skipped exactly this and stranded 7,878 rows on prod
    # 2026-08-19.
    #
    # Deliberately no `record_search_outcome`: the search did NOT miss. It
    # found source material and downloaded it. Charging a 'no_result' would
    # burn the item's search budget and eventually mark a perfectly
    # translatable item 'unsourceable'. The queued row is now responsible for
    # the outcome, and the next tick re-classifies this item through
    # `_split_local_translate_items` anyway — the sidecar is on disk, so it
    # never re-enters this step and the idempotent enqueue makes a repeat a
    # no-op.
    update_wanted_status(item_id, "wanted")
    if queued is None:
        reason = "source already scheduled or previously rejected"
        decision_log.step_skipped(f"source_{fmt}_translation", reason)
        return {
            "wanted_id": item_id,
            "status": "skipped",
            "source_path": source_path,
            "reason": reason,
        }
    decision_log.step_skipped(
        f"source_{fmt}_translation",
        "source subtitle downloaded; translation queued for the automation drain",
    )
    logger.info(
        "Wanted %d: queued the source-%s translation for the drain (source at %s)",
        item_id,
        fmt.upper(),
        source_path,
    )
    return {
        "wanted_id": item_id,
        "status": "queued_for_translation",
        "source_path": source_path,
        "reason": "source subtitle downloaded; the automation queue owns the translation",
    }


# ---------------------------------------------------------------------------
# Step 2: source-language ASS download + translation
# ---------------------------------------------------------------------------


def skip_srt_reason(settings, ass_had_results: bool) -> str | None:
    """Why the SRT steps are skipped for this item, or None to run them.

    The optimisation reads "no ASS from steps 1+2, so the providers likely
    have nothing" — which only holds while ASS availability is a fair proxy
    for subtitle availability. That is true of an anime library and false of
    a live-action one, where SRT is the norm and ASS the exception.

    The two settings never knew about each other. On an install running
    ``wanted_anime_only = False``, the SRT stage was skipped 974 times out of
    974 and never ran once; a title with no ASS anywhere had an English SRT
    waiting at OpenSubtitles (GH #206). So the skip now requires the
    assumption it rests on: an anime-only library.
    """
    if not getattr(settings, "wanted_skip_srt_on_no_ass", True):
        return None
    if ass_had_results:
        return None
    if not getattr(settings, "wanted_anime_only", True):
        # Mixed library: absence of ASS says nothing about SRT.
        return None
    return "no ASS results in steps 1+2 (wanted_skip_srt_on_no_ass)"


def _translate_downloaded_source(file_path, source_path, item_lang, arr_context, source_lang):
    """Apply the same verified score as the deferred path, never a duplicate's score."""
    from translator._helpers import (
        _automatic_whisper_enabled,
        _get_whisper_fallback_min_score,
        _is_whisper_enabled,
    )

    def translate():
        return _translate_from_disk(file_path, source_path, item_lang, arr_context, source_lang)

    if _get_whisper_fallback_min_score() and _is_whisper_enabled() and _automatic_whisper_enabled():
        from translator.whisper_flow import choose_source

        return choose_source(
            file_path,
            source_lang,
            item_lang,
            arr_context,
            fallback=translate,
            path=source_path,
            language=source_lang,
        )
    return translate()


def _translate_from_disk(file_path, source_path, item_lang, arr_context, source_lang):
    """UNKNOWN hits can be saved in either format, regardless of search filter."""
    from translator import _translate_external_ass, translate_srt_from_file

    kwargs = dict(
        target_language=item_lang, arr_context=arr_context or None, source_language=source_lang
    )
    if str(source_path).lower().endswith((".ass", ".ssa")):
        return _translate_external_ass(
            file_path, source_path, target_language_name=language_name(item_lang), **kwargs
        )
    return translate_srt_from_file(file_path, source_path, source="provider_source_srt", **kwargs)


def _try_source_ass_translation(ctx: dict) -> dict | None:
    """Step 2: download a source-language ASS and translate it to the target lang."""
    item = ctx["item"]
    item_id = ctx["item_id"]
    item_lang = ctx["item_lang"]
    settings = ctx["settings"]
    manager = ctx["manager"]
    _pf = ctx["_pf"]
    file_path = ctx["file_path"]

    source_lang = _ctx_source_language(ctx)
    if _source_equals_target(item_lang, source_lang):
        # Translating en→en is not a fallback, it is an LLM round-trip that
        # mangles a perfectly good subtitle (prod 2026-08-30: 1326 same-language
        # events, 1221 poisoned translation-memory rows). Step 1 already
        # searched this language directly; there is nothing left to translate
        # from.
        logger.info(
            "Wanted %d: skipping source-ASS translation — target language (%s) "
            "is the source language",
            item_id,
            item_lang,
        )
        return None

    source_query = ctx["source_query"]
    decision_log.set_step("source_ass_translation")
    try:
        result = manager.search_and_download_best(
            source_query,
            format_filter=SubtitleFormat.ASS,
            must_contain=_pf["must_contain"] or None,
            must_not_contain=_pf["must_not_contain"] or None,
        )
        if not (result and result.content):
            return None

        ctx["ass_had_results"] = True

        base = os.path.splitext(file_path)[0]
        tmp_source_path = f"{base}.{source_lang}.ass"
        from wanted_search.source_retention import (
            disposable_source,
            existing_sources,
            remove_temporary_source,
        )

        preexisting = existing_sources(tmp_source_path)
        try:
            # Use the returned path — save_subtitle may adjust the extension
            # (e.g. if the downloaded file turns out to be SRT, not ASS)
            actual_source_path = manager.save_subtitle(
                result,
                tmp_source_path,
                series_id=series_key_for_item(item),
                movie_id=movie_key_for_item(item),
                instance_name=item.get("instance_name"),
            )
            temporary = disposable_source(
                actual_source_path, source_lang, settings, preexisting=preexisting, item=item
            )
            record_subtitle_download(
                result.provider_name,
                result.subtitle_id,
                source_lang,
                os.path.splitext(actual_source_path)[1].lower().lstrip(".") or "ass",
                file_path,
                result.score,
                score_breakdown=result.score_breakdown,
            )
        except DuplicateSubtitleError as dup_err:
            logger.info(
                "Wanted %d: Duplicate source ASS skipped, using existing %s",
                item_id,
                dup_err.existing_path,
            )
            # existing_path is a PRE-EXISTING file on disk (often the user's
            # own sidecar) — it must never be deleted as "temp cleanup".
            actual_source_path = dup_err.existing_path
            temporary = None
        except (OSError, RuntimeError) as save_error:
            logger.error(
                "Wanted %d: Failed to save source ASS from %s: %s",
                item_id,
                result.provider_name,
                save_error,
            )
            raise  # skip to next step

        deferred = _defer_source_translation(ctx, actual_source_path, "ass")
        if deferred is not None:
            return deferred

        arr_context = _build_arr_context(item)

        job = create_job(file_path, force=False, arr_context=arr_context if arr_context else None)
        update_job(job["id"], "running")
        try:
            from services.live_activity import track

            with track("translation", file_path, job_id=job["id"], target=item_lang):
                translate_result = _translate_downloaded_source(
                    file_path, actual_source_path, item_lang, arr_context, source_lang
                )
        except Exception as trans_error:
            logger.error(
                "Wanted %d: Translation failed for source ASS: %s",
                item_id,
                trans_error,
                exc_info=True,
            )
            update_job(job["id"], "failed", error=str(trans_error))
            record_stat(success=False)
            try:
                remove_temporary_source(actual_source_path, temporary)
            except OSError as e:
                logger.debug("Temp file cleanup failed: %s", e)
            raise  # skip to next step

        # Clean up the temporary source file — but only if this run created
        # it. The DuplicateSubtitleError branch rebinds actual_source_path to
        # a pre-existing user file which must survive.
        try:
            remove_temporary_source(actual_source_path, temporary)
        except OSError as e:
            logger.debug("Temp file cleanup failed: %s", e)

        if translate_result and translate_result.get("success"):
            update_job(
                job["id"],
                "completed",
                result=translate_result,
                error=translate_result.get("error"),
            )
            s = translate_result.get("stats", {})
            record_stat(
                success=True,
                skipped=s.get("skipped", False),
                fmt=s.get("format", ""),
                source=s.get("source", ""),
            )
            logger.info(
                "Wanted %d: Translated source ASS from provider %s",
                item_id,
                result.provider_name,
            )
            _try_auto_sync(
                translate_result.get("output_path"),
                file_path,
                settings,
                item_id=item_id,
                target_language=item_lang,
                item=item,
            )

            from services.mt_provisional import finalize_translation

            finalize_translation(
                item_id,
                item,
                translate_result.get("output_path"),
                item_lang,
                s.get("format") or "ass",
            )
            return {
                "wanted_id": item_id,
                "status": "found",
                "output_path": translate_result.get("output_path"),
                "provider": f"{result.provider_name} (translated)",
            }
        else:
            update_job(
                job["id"],
                "failed",
                result=translate_result,
                error=translate_result.get("error") if translate_result else "Translation failed",
            )
            record_stat(success=False)
            # Later steps may download directly over the newly arrived target.
            # Cancellation and changed inputs stop the whole search.
            reason = (translate_result or {}).get("reason")
            if reason in {"cancelled", "target_changed"}:
                return {"wanted_id": item_id, "status": "stopped", "reason": reason}
    except TranslationAbortedError:
        return _stopped_result(item_id, "provider translation")
    except Exception as e:
        logger.warning(
            "Wanted %d: Source ASS search/translation failed: %s", item_id, e, exc_info=True
        )
    return None


# ---------------------------------------------------------------------------
# Step 3: target-language SRT direct download
# ---------------------------------------------------------------------------


def _try_target_srt_direct(ctx: dict) -> dict | None:
    """Step 3: search providers directly for a target-language SRT subtitle."""
    item = ctx["item"]
    item_id = ctx["item_id"]
    item_lang = ctx["item_lang"]
    settings = ctx["settings"]
    manager = ctx["manager"]
    _pf = ctx["_pf"]
    file_path = ctx["file_path"]
    query = ctx["query"]

    decision_log.set_step("target_srt_direct")
    try:
        result = manager.search_and_download_best(
            query,
            format_filter=SubtitleFormat.SRT,
            min_score=ctx.get("min_target_score", 0),
            must_contain=_pf["must_contain"] or None,
            must_not_contain=_pf["must_not_contain"] or None,
        )
        if not (result and result.content):
            return None

        from translator import get_output_path_for_lang

        output_path = get_output_path_for_lang(file_path, "srt", item_lang)

        if ctx.get("dry_run"):
            return {
                "wanted_id": item_id,
                "status": "found",
                "dry_run": True,
                "output_path": output_path,
                "provider": result.provider_name,
                "score": result.score,
                "format": "srt",
            }
        try:
            # Use the returned path — see comment at Step 1: save_subtitle
            # may rewrite the extension if the format differs.
            saved_path = manager.save_subtitle(
                result,
                output_path,
                series_id=series_key_for_item(item),
                movie_id=movie_key_for_item(item),
                instance_name=item.get("instance_name"),
            )
            record_subtitle_download(
                result.provider_name,
                result.subtitle_id,
                item_lang,
                result.format.value if result.format.value != "unknown" else "srt",
                file_path,
                result.score,
                score_breakdown=result.score_breakdown,
            )
            logger.info(
                "Wanted %d: Provider %s delivered target SRT directly",
                item_id,
                result.provider_name,
            )
            from nfo_export import maybe_write_nfo

            maybe_write_nfo(
                saved_path,
                {
                    "provider": result.provider_name,
                    "source_language": getattr(result, "language", ""),
                    "target_language": item_lang,
                    "score": result.score,
                },
            )
            if not verify_dubtitle_on_keep(saved_path, file_path, settings):
                _flag_dub_mismatch(saved_path)
            _try_auto_sync(
                saved_path,
                file_path,
                settings,
                item_id=item_id,
                target_language=item_lang,
                item=item,
            )
            delete_wanted_item(item_id)
            return {
                "wanted_id": item_id,
                "status": "found",
                "output_path": saved_path,
                "provider": result.provider_name,
            }
        except DuplicateSubtitleError as dup_err:
            logger.info(
                "Wanted %d: Duplicate target SRT skipped, already at %s",
                item_id,
                dup_err.existing_path,
            )
            delete_wanted_item(item_id)
            return {
                "wanted_id": item_id,
                "status": "duplicate_skipped",
                "output_path": dup_err.existing_path,
                "provider": result.provider_name,
            }
        except (OSError, RuntimeError) as save_error:
            logger.error(
                "Wanted %d: Failed to save target SRT from %s: %s",
                item_id,
                result.provider_name,
                save_error,
            )
            # Fall through to next step
    except Exception as e:
        logger.warning("Wanted %d: Direct target SRT search failed: %s", item_id, e, exc_info=True)
    return None


# ---------------------------------------------------------------------------
# Step 4: source-language SRT download + translation
# ---------------------------------------------------------------------------


def _try_source_srt_translation(ctx: dict) -> dict | None:
    """Step 4: download a source-language SRT and translate it to the target lang."""
    item = ctx["item"]
    item_id = ctx["item_id"]
    item_lang = ctx["item_lang"]
    settings = ctx["settings"]
    manager = ctx["manager"]
    _pf = ctx["_pf"]
    file_path = ctx["file_path"]

    source_lang = _ctx_source_language(ctx)
    if _source_equals_target(item_lang, source_lang):
        # Same rationale as Step 2 — see _try_source_ass_translation.
        logger.info(
            "Wanted %d: skipping source-SRT translation — target language (%s) "
            "is the source language",
            item_id,
            item_lang,
        )
        return None

    source_query = ctx.get("source_query")
    if source_query is None:
        source_query = build_query_from_wanted(item)
        source_query.languages = [source_lang]
        ctx["source_query"] = source_query

    decision_log.set_step("source_srt_translation")
    try:
        result = manager.search_and_download_best(
            source_query,
            format_filter=SubtitleFormat.SRT,
            must_contain=_pf["must_contain"] or None,
            must_not_contain=_pf["must_not_contain"] or None,
        )
        if not (result and result.content):
            return None

        base = os.path.splitext(file_path)[0]
        tmp_source_path = f"{base}.{source_lang}.srt"
        from wanted_search.source_retention import (
            disposable_source,
            existing_sources,
            remove_temporary_source,
        )

        preexisting = existing_sources(tmp_source_path)
        try:
            actual_source_path = manager.save_subtitle(
                result,
                tmp_source_path,
                series_id=series_key_for_item(item),
                movie_id=movie_key_for_item(item),
                instance_name=item.get("instance_name"),
            )
            temporary = disposable_source(
                actual_source_path, source_lang, settings, preexisting=preexisting, item=item
            )
            record_subtitle_download(
                result.provider_name,
                result.subtitle_id,
                source_lang,
                os.path.splitext(actual_source_path)[1].lower().lstrip(".") or "srt",
                file_path,
                result.score,
                score_breakdown=result.score_breakdown,
            )
        except DuplicateSubtitleError as dup_err:
            logger.info(
                "Wanted %d: Duplicate source SRT skipped, using existing %s",
                item_id,
                dup_err.existing_path,
            )
            # existing_path is a PRE-EXISTING file on disk (often the user's
            # own sidecar) — it must never be deleted as "temp cleanup".
            actual_source_path = dup_err.existing_path
            temporary = None
        except (OSError, RuntimeError) as save_error:
            logger.error(
                "Wanted %d: Failed to save source SRT from %s: %s",
                item_id,
                result.provider_name,
                save_error,
            )
            raise  # skip to next step

        deferred = _defer_source_translation(ctx, actual_source_path, "srt")
        if deferred is not None:
            return deferred

        arr_context = _build_arr_context(item)

        job = create_job(file_path, force=False, arr_context=arr_context if arr_context else None)
        update_job(job["id"], "running")
        try:
            from services.live_activity import track

            with track("translation", file_path, job_id=job["id"], target=item_lang):
                translate_result = _translate_downloaded_source(
                    file_path, actual_source_path, item_lang, arr_context, source_lang
                )
        except Exception as trans_error:
            logger.error(
                "Wanted %d: Translation failed for source SRT: %s",
                item_id,
                trans_error,
                exc_info=True,
            )
            update_job(job["id"], "failed", error=str(trans_error))
            record_stat(success=False)
            try:
                remove_temporary_source(actual_source_path, temporary)
            except OSError as e:
                logger.debug("Temp file cleanup failed: %s", e)
            raise  # skip to next step

        # Clean up the temporary source file — but only if this run created
        # it. The DuplicateSubtitleError branch rebinds actual_source_path to
        # a pre-existing user file which must survive.
        try:
            remove_temporary_source(actual_source_path, temporary)
        except OSError as e:
            logger.debug("Temp file cleanup failed: %s", e)

        if translate_result and translate_result.get("success"):
            update_job(
                job["id"],
                "completed",
                result=translate_result,
                error=translate_result.get("error"),
            )
            s = translate_result.get("stats", {})
            record_stat(
                success=True,
                skipped=s.get("skipped", False),
                fmt=s.get("format", ""),
                source=s.get("source", ""),
            )
            logger.info(
                "Wanted %d: Translated source SRT from provider %s",
                item_id,
                result.provider_name,
            )
            _try_auto_sync(
                translate_result.get("output_path"),
                file_path,
                settings,
                item_id=item_id,
                target_language=item_lang,
                item=item,
            )

            from services.mt_provisional import finalize_translation

            finalize_translation(
                item_id,
                item,
                translate_result.get("output_path"),
                item_lang,
                s.get("format") or "srt",
            )
            return {
                "wanted_id": item_id,
                "status": "found",
                "output_path": translate_result.get("output_path"),
                "provider": f"{result.provider_name} (translated)",
            }
        else:
            update_job(
                job["id"],
                "failed",
                result=translate_result,
                error=translate_result.get("error") if translate_result else "Translation failed",
            )
            record_stat(success=False)
            # Later steps may download directly over the newly arrived target.
            # Cancellation and changed inputs stop the whole search.
            reason = (translate_result or {}).get("reason")
            if reason in {"cancelled", "target_changed"}:
                return {"wanted_id": item_id, "status": "stopped", "reason": reason}
    except TranslationAbortedError:
        return _stopped_result(item_id, "provider translation")
    except Exception as e:
        logger.warning(
            "Wanted %d: Source SRT search/translation failed: %s", item_id, e, exc_info=True
        )
    return None


# ---------------------------------------------------------------------------
# Step 5: fallback to translate_file (embedded-subtitle pipeline)
# ---------------------------------------------------------------------------


def _fallback_translate_file(ctx: dict) -> dict:
    """Step 5: defer to translator.translate_file which handles embedded subs.

    Called last when providers produced nothing for the wanted item. When
    auto_translate is off this just marks the item as not_found.
    """
    item = ctx["item"]
    item_id = ctx["item_id"]
    item_lang = ctx["item_lang"]
    auto_translate = ctx["auto_translate"]
    file_path = ctx["file_path"]

    existing = _target_subtitle_on_disk(ctx)
    if existing:
        # Reached directly by the sidecar-translate phase and the automation
        # drain, which never pass the Step-1 guard in _run_search_steps. No
        # outcome is booked: these paths have no backoff gate, so a miss per
        # tick would walk the item to 'unsourceable' within a day. Searching
        # for a better real subtitle is the scheduled search's job.
        from translator.errors import TARGET_SUBTITLE_EXISTS

        detail = f"a real target subtitle exists ({os.path.basename(existing)})"
        decision_log.step_skipped("translate_fallback", detail)
        update_wanted_status(item_id, "wanted")
        return {
            "wanted_id": item_id,
            "status": "skipped",
            "reason": TARGET_SUBTITLE_EXISTS,
            "error": detail,
        }

    if not auto_translate:
        logger.debug(
            "Wanted %d: auto_translate disabled, no subtitle found without translation", item_id
        )
        # Funnel no-result through record_search_outcome so failure_kind
        # and retry_after are set — otherwise the item ends up legacy_frozen.
        from services.wanted_search_runner import record_search_outcome

        update_wanted_status(item_id, "wanted")
        record_search_outcome(item_id, kind="no_result")
        return {
            "wanted_id": item_id,
            "status": "not_found",
            "reason": "No subtitle found; translation disabled",
        }
    try:
        from translator import translate_file

        arr_context = _build_arr_context(item)
        # Keep the effective provider restriction, including targeted rechecks.
        filters = ctx.get("_pf")
        if filters is None:
            filters = _load_profile_filters(item, item_id)
        if filters.get("enabled_providers"):
            arr_context["allowed_providers"] = list(filters["enabled_providers"])
        if filters.get("scoring_preset"):
            arr_context["scoring_preset"] = filters["scoring_preset"]
        job = create_job(file_path, force=False, arr_context=arr_context if arr_context else None)
        update_job(job["id"], "running")
        # Prefer the item's profile source language (per-profile translation
        # direction); translate_file falls back to the global source when None.
        profile_source = None
        try:
            from services.mt_provisional import _resolve_profile_for_item

            prof = _resolve_profile_for_item(item)
            profile_source = (prof or {}).get("source_language") or None
        except Exception:  # pragma: no cover - defensive
            profile_source = None
        from services.live_activity import track

        with track("translation", file_path, job_id=job["id"], target=item_lang):
            translate_result = translate_file(
                file_path,
                target_language=item_lang,
                arr_context=arr_context if arr_context else None,
                source_language=profile_source,
            )

        if translate_result["success"]:
            update_job(
                job["id"], "completed", result=translate_result, error=translate_result.get("error")
            )
            s = translate_result.get("stats", {})
            record_stat(
                success=True,
                skipped=s.get("skipped", False),
                fmt=s.get("format", ""),
                source=s.get("source", ""),
            )
            if translate_result["stats"].get("skipped"):
                delete_wanted_item(item_id)
                return {
                    "wanted_id": item_id,
                    "status": "found",
                    "output_path": translate_result.get("output_path"),
                    "provider": "translate_pipeline",
                }
            else:
                # A genuine new machine translation was produced (embedded
                # fallback). Flag it + keep the wanted provisional per profile
                # (feature #8), same as the other translate-completion sites.
                from services.mt_provisional import finalize_translation

                finalize_translation(
                    item_id,
                    item,
                    translate_result.get("output_path"),
                    item_lang,
                    translate_result.get("stats", {}).get("format") or "ass",
                )
                return {
                    "wanted_id": item_id,
                    "status": "found",
                    "output_path": translate_result.get("output_path"),
                    "provider": translate_result.get("stats", {}).get("source", "unknown"),
                }
        else:
            error = translate_result.get("error", "Translation failed")
            update_job(job["id"], "failed", result=translate_result, error=error)
            record_stat(success=False)
            # A failed translation is an environment fault (LLM down, quota),
            # not a property of the item — 'failed' would be terminal (the
            # selector never picks it up again; prod 2026-08-04 buried 21
            # rows that way during an Ollama outage). Book it on the
            # error-backoff curve instead; the status stays untouched, so the
            # row keeps 'wanted' on the sidecar/automation paths and the
            # finally-net restores it on the search path.
            from services.wanted_search_runner import record_search_outcome

            record_search_outcome(item_id, kind="translation_error", error_message=error)
            failed = {
                "wanted_id": item_id,
                "status": "failed",
                "error": error,
            }
            # The comment above draws the line between an environment fault and
            # a property of the item. "This source has no dialogue" is the
            # second kind, and the automation queue needs to be able to tell:
            # it walked the backoff ladder over signs-and-songs tracks, ten
            # attempts each, for a verdict that reads the same every time.
            reason = translate_result.get("reason")
            if reason:
                failed["reason"] = reason
            return failed
    except TranslationAbortedError:
        # The scheduler asked this tick to stop. Booking it as a translation
        # failure would spend the item's attempt and put it on the backoff
        # curve for work that was never tried — the runner has its own
        # release_for_retry() branch for exactly this, and it only sees the
        # exception if nothing in between converts it into a result.
        #
        # This function owns a job row of its own, though, and left it on
        # 'running' when the exception went straight past: the sandbox VM
        # cancelled three times and watched get_pending_job_count() climb
        # 1 -> 2 -> 3 and stay there, so the queue reported active work that
        # nothing was doing. Close it as cancelled — a terminal state that is
        # not 'failed', because nothing failed.
        with contextlib.suppress(Exception):
            update_job(job["id"], "cancelled", error="stopped by the scheduler")
        raise
    except Exception as e:
        error = str(e)
        # Roll back first, or none of the bookkeeping below can land. A failed
        # flush leaves the session in "rolled back due to a previous exception"
        # and every further statement on it raises the same error, including
        # the three calls in this handler — and the next item's, because the
        # session is per thread and outlives one item.
        #
        # Prod 2026-09-27 22:30: the appdata backup restarted Postgres under a
        # running tick, and the one lost connection turned into 98 identical
        # "Can't reconnect until invalid transaction is rolled back" failures,
        # one per remaining item, none of them booked anywhere.
        with contextlib.suppress(Exception):
            from extensions import db as _db

            _db.session.rollback()
        try:
            update_job(job["id"], "failed", error=error)
        except Exception as e:
            logger.debug(
                "Failed to update job to failed status (job may not have been created): %s", e
            )
        with contextlib.suppress(Exception):
            record_stat(success=False)
        logger.exception("Wanted %d: Process failed: %s", item_id, error)
        # Same reasoning as the translate-failure exit above: transient
        # fault, error backoff, never the terminal 'failed' status.
        from services.wanted_search_runner import record_search_outcome

        record_search_outcome(item_id, kind="translation_error", error_message=error)
        return {
            "wanted_id": item_id,
            "status": "failed",
            "error": error,
        }


ARR_CONTEXT_KEYS = (
    "instance_name",
    "original_language",
    "originalLanguage",
    "sonarr_series_id",
    "sonarr_episode_id",
    "radarr_movie_id",
    "standalone_series_id",
    "standalone_movie_id",
)


def _build_arr_context(item: dict) -> dict:
    """Return a minimal arr_context dict for translator glossary / integration lookup.

    Standalone ids travel along so the translation (also a retried job) uses
    the title's profile backend and glossary.
    """
    from translator.search_metadata import wanted_identity

    arr_context = wanted_identity(item)
    for key in ARR_CONTEXT_KEYS:
        if item.get(key):
            arr_context[key] = item[key]
    return arr_context


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def process_wanted_item(
    item_id: int,
    auto_translate: bool | None = None,
    dry_run: bool = False,
    bypass_existing_target_check: bool = False,
    allow_translate_fallback: bool = True,
    defer_translation: bool = False,
    min_target_score: int = 0,
) -> dict:
    """Full pipeline for one item: search -> download best -> translate.

    Args:
        item_id: The wanted item to process.
        defer_translation: When ``True``, Steps 2 and 4 download the source
            subtitle and hand the translation to the automation drain instead
            of running it on this thread. Set by the scheduled search when a
            drain exists; ``False`` everywhere else so manual and API callers
            keep today's behaviour.
        allow_translate_fallback: When ``False``, stop before Step 5 and
            report ``not_found`` instead of running the embedded/translate
            fallback. Step 5 is an ffmpeg extraction plus a full LLM
            translation — minutes of work that cannot be interrupted once
            started. The scheduled search passes ``False`` when the
            subtitle-automation queue is enabled, so that work belongs to the
            drain worker: run inside the search's thread pool it made the tick
            unstoppable, because cancelling only cancels *pending* futures
            while the pool's shutdown waits on whatever is in flight (prod
            2026-08-14, recorded as ``timeout_abandoned``). Installs with
            automation off keep the inline fallback — nothing would drain a
            queued item there. Default ``True`` preserves the prior behaviour
            for manual searches and the API.
        auto_translate: Override for the translate gate. ``None`` (default)
            reads ``settings.wanted_auto_translate`` as before. Passing
            ``False`` forces ORIGINAL-ONLY mode (skip the source-language
            translate steps 2/4/5) — used by the provisional-MT re-seek job
            (feature #8b) to look for a genuine provider/embedded original
            without re-translating. ``True`` forces translation on.
        dry_run: When ``True``, PREVIEW only — a genuine provider original
            found via Step 1 (target ASS direct) or Step 3 (target SRT
            direct) short-circuits BEFORE ``save_subtitle`` /
            ``record_subtitle_download`` / ``delete_wanted_item`` and returns
            ``{"status": "found", "dry_run": True, "provider", "score",
            "output_path"}`` instead. Nothing is written to disk or the DB.
            The normal "found" path is atomic (search -> download -> save ->
            record -> delete, all before returning) so there is no other
            point at which a caller can pause it — ``dry_run`` exists for
            that purpose. Step 5 (embedded/translate fallback) is NOT
            preview-safe (it triggers real extraction/translation as a side
            effect of computing its own result) — in dry_run mode the
            orchestrator stops before Step 5 and reports
            ``{"status": "not_found", "dry_run": True}``. Used by the
            provisional-MT re-seek job (feature #8b Phase 2 Task 2) to detect
            a qualifying original before deciding replace-vs-notify.
            Default ``False`` preserves the exact prior behaviour.
            Scope note: ``dry_run`` only guards the PROVIDER-SEARCH write path
            (Steps 1/3/5). The pre-flight gates that run before it
            (``_check_profile_cutoff_and_audio``, ``_check_existing_sidecar``
            unless bypassed, ``_check_max_search_attempts``) can still mutate
            the wanted row or delete it — their outcomes are deterministic
            file-presence/attempt-count facts independent of whether a
            provider search happens, so letting them run identically in
            preview and real calls is intentional, not an oversight.
        bypass_existing_target_check: When ``True``, skip the early
            "target-language sidecar already exists" short-circuit
            (``_check_existing_sidecar``). Provisional-MT items already HAVE
            a target-language sidecar — it IS the machine translation being
            re-sought against — so the ordinary gate (which only checks file
            presence, not provenance) would otherwise make the re-seek job a
            permanent no-op for MT rows saved as ``.ass``. Used by
            ``services.mt_reseek`` on both the preview and (for
            ``auto_replace``) the real write call. Default ``False``
            preserves the exact prior behaviour.
        min_target_score: Lowest score a target-language provider result may
            have (Steps 1 and 3). The best result can fail to download, and the
            next one is taken instead: a floor checked on a preview alone does
            not hold for what is installed. Default ``0``: no floor.

    Returns:
        dict: {wanted_id, status, output_path, provider, error}
    """
    # NOTE: item_id-only API ist absichtlich — der Caller (ThreadPoolExecutor) übergibt
    # nur die ID damit jeder Thread seinen eigenen DB-Session-Scope bekommt.
    # Trade-off: N einzelne SELECTs statt 1 Bulk-Fetch. Akzeptiert, solange
    # wanted_search_max_items_per_run < 200 bleibt (typisch: 50).
    item = get_wanted_item(item_id)
    if not item:
        return {"wanted_id": item_id, "status": "error", "error": "Item not found"}

    # A standalone file now outside its folder / the media folder is never
    # probed, inspected or searched (the row is kept; a rescan drops it).
    from services.standalone_library import wanted_item_path_refusal

    refusal = wanted_item_path_refusal(item)
    if refusal:
        return {"wanted_id": item_id, "status": "skipped", "reason": refusal}

    settings = get_settings()
    item_lang = item.get("target_language") or settings.target_language
    _pf = _load_profile_filters(item, item_id)

    skip = _check_profile_cutoff_and_audio(item, item_id, item_lang, _pf)
    if skip is not None:
        return skip

    if not bypass_existing_target_check:
        skip = _check_existing_sidecar(item, item_id, item_lang, settings)
        if skip is not None:
            return skip

    skip = _check_max_search_attempts(item, item_id, settings)
    if skip is not None:
        return skip

    prior_status = item.get("status") or "wanted"
    update_wanted_status(item_id, "searching")
    # search_count + last_search_at are bumped at no-result exits via
    # record_search_outcome — keeping it the single mutation point keeps
    # failure_kind in sync with the count and avoids legacy_frozen rows.
    # From here on, every exit must leave a real status behind: the scheduled
    # selector only picks status='wanted', so a leaked 'searching' row is
    # invisible to every future run. The finally-net below restores the
    # pre-flip status on any exit (stop, exception, forgotten path) that
    # would otherwise strand the row (prod 2026-08-19: 7,878 stranded rows).
    # Always on, unlike the decision log, and wrapping the forced branch too:
    # record_search_outcome reads it to tell a genuine miss from a search no
    # provider answered.
    reach_token = provider_reach.start()
    try:
        from services.live_activity import track

        with track("wanted_search", item.get("file_path"), target=item_lang):
            return _search_flipped_item(
                item,
                item_id,
                item_lang,
                _pf,
                settings,
                auto_translate=auto_translate,
                dry_run=dry_run,
                allow_translate_fallback=allow_translate_fallback,
                defer_translation=defer_translation,
                target_on_disk_is_mt=bypass_existing_target_check,
                min_target_score=min_target_score,
            )
    finally:
        provider_reach.finish(reach_token)
        _restore_if_left_searching(item_id, prior_status)


def _search_flipped_item(
    item: dict,
    item_id: int,
    item_lang: str,
    _pf: dict,
    settings,
    *,
    auto_translate: bool | None,
    dry_run: bool,
    allow_translate_fallback: bool,
    defer_translation: bool = False,
    target_on_disk_is_mt: bool = False,
    min_target_score: int = 0,
) -> dict:
    """Body of ``process_wanted_item`` after the flip to ``searching``.

    Extracted so the caller can guarantee — in one ``finally`` — that no exit
    leaves the row in ``searching``.
    """
    file_path = item["file_path"]
    if not os.path.exists(file_path):
        # A vanished file is usually a mount/permission fault, not a property
        # of the item — 'failed' would be terminal (the selector never picks
        # it up again; RC 2026-08-20 buried 1,246 rows that way). Book it on
        # the error-backoff curve and let the finally-net restore 'wanted'.
        from services.wanted_search_runner import record_search_outcome

        record_search_outcome(
            item_id, kind="file_missing", error_message=f"File not found: {file_path}"
        )
        return {
            "wanted_id": item_id,
            "status": "skipped",
            "reason": "file_missing",
            "error": f"File not found: {file_path}",
        }

    # A revived item's first search asks only the provider that revived it
    # (Forgejo #37); every query below inherits the narrowed list through _pf.
    from services.wanted_revive import targeted_providers

    revive_targets = targeted_providers(item, _pf.get("enabled_providers") or [])
    if revive_targets:
        _pf = {**_pf, "enabled_providers": revive_targets}

    subtitle_type = item.get("subtitle_type", "full")
    manager = get_provider_manager()

    # Forced subtitle handling: download-only, no translation
    if subtitle_type == "forced":
        with decision_log.session(item, "forced"):
            result = _process_forced_wanted_item(item, item_id, item_lang, manager, _pf)
        _end_targeted_pass(item_id, revive_targets, dry_run)
        return result

    # Build primary target-language query shared across Step 1 / Step 3
    query = build_query_from_wanted(item)
    query.languages = [item_lang]
    # This item waits for the dialogue subtitle. Forced and signs & songs
    # files go to its [Forced] sibling; saved here they would sit under the
    # normal name, and translated they would become a "full" subtitle.
    query.full_only = True

    # Provider profile: restrict providers + swap the scoring weight set for
    # every search of this item (target and source language alike), so these
    # are applied before the source_query deepcopy below.
    query.allowed_providers = list(_pf.get("enabled_providers") or [])
    query.scoring_preset = _pf.get("scoring_preset", "") or ""

    # Source-language copy for Steps 2/4 — taken before profile-specific
    # hi/forced preferences are applied, matching the previous fresh-build
    # behavior of _try_source_ass_translation.
    source_lang = _item_source_language(item, settings)
    source_query = copy.deepcopy(query)
    source_query.languages = [source_lang]

    query.hi_preference = _pf.get("hi_preference", "include")
    # forced_scoring no longer applies: this query only sees full subtitles
    # (full_only), so "only" would merely mark every candidate -999 and keep
    # them. The profile's download_full / prefer_signs replace it.

    ctx = {
        "item": item,
        "item_id": item_id,
        "settings": settings,
        "item_lang": item_lang,
        "_pf": _pf,
        "file_path": file_path,
        "is_upgrade": bool(item.get("upgrade_candidate")),
        "current_score": item.get("current_score", 0),
        "manager": manager,
        "auto_translate": (
            getattr(settings, "wanted_auto_translate", True)
            if auto_translate is None
            else bool(auto_translate)
        ),
        "query": query,
        "source_query": source_query,
        "source_language": source_lang,
        "ass_had_results": False,
        "dry_run": dry_run,
        "allow_translate_fallback": allow_translate_fallback,
        "defer_translation": defer_translation,
        # mt_reseek: the target sidecar on disk is the machine translation
        # being re-sought against, not a real subtitle to protect.
        "target_on_disk_is_mt": target_on_disk_is_mt,
        "min_target_score": min_target_score,
    }

    # Decision log: record the whole selection pipeline for this item so the
    # user can later see WHY a subtitle was chosen (or why none was found).
    _dlog_enabled = getattr(settings, "decision_log_enabled", True)
    if _dlog_enabled:
        decision_log.start(item)
        if revive_targets:
            decision_log.targeted_pass(revive_targets)
    try:
        result = _run_search_steps(ctx)
        if _dlog_enabled:
            _finalize_decision_log(item_id, result, dry_run)
        _end_targeted_pass(item_id, revive_targets, dry_run)
        return result
    finally:
        decision_log.finish()


def _end_targeted_pass(item_id: int, revive_targets: list[str] | None, dry_run: bool) -> None:
    """Close the targeted pass once the steps ran. Best-effort: bookkeeping must
    not turn a finished search into an error."""
    if not revive_targets or dry_run:
        return
    try:
        from services.wanted_revive import finish_targeted_pass

        finish_targeted_pass(item_id, used=revive_targets)
    except Exception:  # noqa: BLE001
        logger.warning("Wanted %d: could not end the targeted pass", item_id, exc_info=True)


def _restore_if_left_searching(item_id: int, prior_status: str) -> None:
    """Safety net: restore the pre-flip status when an exit leaked ``searching``.

    Exits that wrote a real status ('extracted', a successful download that
    deleted the row, a manual 'failed') are left alone; anything still
    'searching' goes back to the status it had when the search began
    ('wanted' normally, 'provisional' for mt_reseek rows), so the next run
    can pick it up. The row's current error text is carried over — outcome
    exits (file_missing, translation_error) record their message just before
    this net runs, and restoring with the default ``error=""`` used to wipe
    it off the Health page.
    """
    try:
        current = get_wanted_item(item_id)
        if current and current.get("status") == "searching":
            update_wanted_status(item_id, prior_status, error=current.get("error") or "")
    except Exception:  # noqa: BLE001 — the net must never break the exit path
        logger.warning(
            "Wanted %d: could not restore row out of 'searching'", item_id, exc_info=True
        )


def _stopped_result(item_id: int, next_step: str) -> dict:
    """Leave the item where it is because a stop was requested.

    Deliberately does NOT call ``record_search_outcome``: that sets
    ``failure_kind`` and ``retry_after``, so charging a cancelled item for a
    search it was never allowed to finish would push it into a backoff it did
    not earn. The item keeps its state and the next run picks it up unchanged —
    ``process_wanted_item``'s finally-net restores the pre-flip status, so the
    row does not stay in 'searching'.

    The status is neither ``found`` nor ``failed``, so the runner counts it as
    skipped rather than recording a failure.
    """
    logger.info("Wanted %d: stop requested — not starting %s", item_id, next_step)
    return {
        "wanted_id": item_id,
        "status": "stopped",
        "reason": f"cancelled before {next_step}",
    }


def _target_subtitle_on_disk(ctx: dict) -> str | None:
    """A target-language sidecar already on disk, under any alias — or None.

    The upgrade flag alone missed rows that carry a real subtitle without it
    (standalone items) and every path that skips the Step-1 guard; each of
    them machine-translated beside the real subtitle.
    """
    file_path = ctx.get("file_path")
    lang = ctx.get("item_lang")
    if not (file_path and lang) or ctx.get("target_on_disk_is_mt"):
        return None
    from services.sidecar_lookup import is_partial, matching_sidecars
    from services.suspect_sidecars import _discounted

    # A sidecar quarantined as another episode's subtitle serves nobody, and
    # one holding signs/credits only keeps the episode wanted (the scanner
    # discounts it the same way): stopping here would leave it untranslated
    # for good (prod 2026-11-12, a 4-line ".de.srt").
    for path, parsed in matching_sidecars(file_path, lang):
        if not is_partial(parsed) and not _discounted(path, file_path):
            return path
    return None


def _upgrade_not_found(ctx: dict) -> dict:
    """End an upgrade search after Step 1: only a real target ASS may replace.

    An upgrade candidate already has a genuine target-language subtitle. What
    Steps 2-5 could put in its place is a machine translation (Steps 2, 4, 5)
    or an SRT written without any score comparison (Step 3) — neither is an
    upgrade, and the first contradicts the owner's rule that a self-made
    translation is always the last resort (2026-09-13). Prod 2026-09-24: 116
    files had gained a machine translation after a real subtitle of the same
    language was already there.

    Charged as a plain no-result search, like the other exits, so the item
    keeps its normal backoff instead of being retried every tick.
    """
    item_id = ctx["item_id"]
    reason = "upgrade candidate: only a genuine target-language ASS replaces the existing subtitle"
    decision_log.step_skipped("source_ass_translation", reason)
    if ctx.get("dry_run"):
        return {"wanted_id": item_id, "status": "not_found", "dry_run": True, "reason": reason}

    from services.wanted_search_runner import record_search_outcome

    update_wanted_status(item_id, "wanted")
    record_search_outcome(item_id, kind="no_result")
    return {"wanted_id": item_id, "status": "not_found", "reason": reason}


def _run_search_steps(ctx: dict) -> dict:
    """Run search Steps 1-5 for one wanted item. Extracted from
    ``process_wanted_item`` so the decision log can wrap the whole sequence.

    Each step is a full provider search — every enabled provider, with its own
    retries — so the gaps between them are the only place inside an item where
    a stop can take effect, and they are safe ones: a step searches and, on a
    hit, downloads and saves, leaving nothing half-written at the boundary.

    Without these checks an item that had already started ran all five steps
    regardless. Prod 2026-08-15: after a cancelled tick's item loop stopped at
    71s, the log carried eight more provider retries, downloads and a remux for
    nearly four minutes — items finishing the steps they had left.
    """
    item = ctx["item"]
    item_id = ctx["item_id"]
    settings = ctx["settings"]

    if abort_requested():
        return _stopped_result(item_id, "Step 1")

    # Step 1: target-language ASS direct
    from services.live_activity import update as activity_update

    activity_update(stage="ASS", source=None)
    result = _try_target_ass_direct(ctx)
    if result is not None:
        return result

    if ctx.get("is_upgrade") or _target_subtitle_on_disk(ctx):
        return _upgrade_not_found(ctx)

    if abort_requested():
        return _stopped_result(item_id, "Step 2")

    # Step 2: source-language ASS + translate (guarded by auto_translate)
    if ctx["auto_translate"]:
        activity_update(stage="ASS", source=_ctx_source_language(ctx))
        result = _try_source_ass_translation(ctx)
        if result is not None:
            return result
    else:
        logger.debug("Wanted %d: auto_translate disabled, skipping source ASS translation", item_id)
        decision_log.step_skipped("source_ass_translation", "auto_translate disabled")

    # Per-series format requirement: "require_ass" never falls back to SRT
    # provider results, regardless of what Steps 1+2 returned.
    from services.media_ids import series_key_for_item
    from services.series_format import REQUIRE_ASS, get_series_format_requirement

    _require_ass = (
        get_series_format_requirement(series_key_for_item(item), item.get("instance_name"))
        == REQUIRE_ASS
    )
    if _require_ass:
        logger.info("Wanted %d: series requires ASS subtitles, skipping SRT steps", item_id)
        decision_log.step_skipped(
            "target_srt_direct", "series requires ASS (never falls back to SRT)"
        )

    _skip_reason = None if _require_ass else skip_srt_reason(settings, ctx["ass_had_results"])
    _skip_srt = _require_ass or _skip_reason is not None
    if _skip_srt and not _require_ass:
        logger.debug("Wanted %d: %s, skipping SRT steps", item_id, _skip_reason)
        decision_log.step_skipped("target_srt_direct", _skip_reason)
    if not _skip_srt:
        if abort_requested():
            return _stopped_result(item_id, "Step 3")

        # Step 3: target-language SRT direct
        activity_update(stage="SRT", source=None)
        result = _try_target_srt_direct(ctx)
        if result is not None:
            return result

        if abort_requested():
            return _stopped_result(item_id, "Step 4")

        # Step 4: source-language SRT + translate (guarded by auto_translate)
        if ctx["auto_translate"]:
            activity_update(stage="SRT", source=_ctx_source_language(ctx))
            result = _try_source_srt_translation(ctx)
            if result is not None:
                return result
        else:
            decision_log.step_skipped("source_srt_translation", "auto_translate disabled")

    # Step 5: fallback to translate_file (embedded subtitle pipeline).
    # NOT preview-safe (extraction/translation happen as a side effect of
    # computing translate_file's own result) — dry_run stops here instead of
    # entering it. See process_wanted_item's dry_run docstring.
    if ctx.get("dry_run"):
        logger.debug(
            "Wanted %d: dry_run stops before the embedded/translate fallback (Step 5)", item_id
        )
        return {"wanted_id": item_id, "status": "not_found", "dry_run": True}
    if abort_requested():
        # The most important of these checks: Step 5 is an ffmpeg extraction
        # plus a full LLM translation, minutes long and uninterruptible once
        # started. Entering it after a stop request is the single worst thing
        # this function can do to a wind-down.
        return _stopped_result(item_id, "Step 5")
    if not ctx.get("allow_translate_fallback", True):
        # Step 5 is an ffmpeg extraction plus a full LLM translation —
        # minutes, and uninterruptible once started. Run inside the scheduled
        # search's thread pool it made the tick unstoppable: on cancel the
        # pool's shutdown(wait=True) blocks on whatever is in flight, so a 60s
        # grace could never be met and the run was recorded as
        # timeout_abandoned (prod 2026-08-14). Most embedded/sidecar work
        # reaches the automation queue through classification (scan-time
        # routing and the tick's enqueue phase); an embedded source-language
        # track does not, so it is handed over here. It is still a no-result
        # exit and must be charged as one; skipping the bookkeeping stranded
        # every such row in 'searching', invisible to all future runs (prod
        # 2026-08-19: 7,878 rows, ~1,600 per tick).
        from services.wanted_search_runner import record_search_outcome

        logger.debug("Wanted %d: translate fallback (Step 5) left to the caller", item_id)
        if _queue_embedded_source(ctx):
            update_wanted_status(item_id, "wanted")
            return {
                "wanted_id": item_id,
                "status": "queued_for_translation",
                "reason": "Automatic speech fallback scheduled",
            }
        decision_log.step_skipped(
            "translate_fallback", "automation queue owns extraction/translation"
        )
        update_wanted_status(item_id, "wanted")
        record_search_outcome(item_id, kind="no_result")
        return {
            "wanted_id": item_id,
            "status": "not_found",
            "reason": "no provider result; translate fallback belongs to the automation queue",
        }
    decision_log.set_step("translate_fallback")
    activity_update(stage="embedded", source=_ctx_source_language(ctx))
    return _fallback_translate_file(ctx)


def _queue_embedded_source(ctx: dict) -> bool:
    """Defer embedded translation or automatic transcription to the worker.

    Return True for a queued speech job, which owns the search outcome.
    Embedded hits keep the existing provider no-result accounting.

    The tick's classification only routes an embedded *target* track and an
    external source sidecar. A requeued item whose source is an embedded track
    in another language reached neither: prod 2026-11-11 held 134 German-wanted
    episodes with a full English track that were never translated, each in a
    month of no-result backoff. ``embedded_languages`` already excludes the
    target and image formats; ``translate_file`` picks the stream itself.
    """
    if not ctx["auto_translate"]:
        return False
    from config_language_data import normalize_language_code

    settings = ctx["settings"]
    strict_source = None
    if not getattr(settings, "auto_translate_any_source", True):
        # translate_file accepts only the preferred source then; queueing any
        # other track would send the drain on to providers and Whisper.
        # Same direction as Step 5: the profile's source, else the global one.
        strict_source = normalize_language_code(
            ctx.get("source_language") or _item_source_language(ctx["item"], settings)
        )
    sources = [
        lang
        for lang in (
            normalize_language_code(e.get("lang") or "")
            for e in ctx["item"].get("embedded_languages") or []
        )
        if lang and (strict_source is None or lang == strict_source)
    ]
    speech = not sources
    if speech:
        from translator._helpers import _automatic_whisper_enabled, _is_whisper_enabled
        from whisper.audio import normalize_audio_language

        if not (_is_whisper_enabled() and _automatic_whisper_enabled()):
            return False
        lang = normalize_audio_language(_ctx_source_language(ctx))
        if not lang or _source_equals_target(ctx["item_lang"], lang):
            return False
        sources = [lang]
    from db.models.core import SubtitleAutomationQueueEntry
    from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository

    try:
        queued = SubtitleAutomationQueueRepository().enqueue(
            only_new=True,
            wanted_item_id=ctx["item_id"],
            file_path=ctx["file_path"],
            target_language=ctx["item_lang"],
            task_type=SubtitleAutomationQueueEntry.TASK_SIDECAR_TRANSLATE,
            source_language=sources[0],
        )
    except Exception as exc:  # noqa: BLE001 — the no-result exit must still be booked
        logger.warning(
            "Wanted %d: could not queue the embedded translation: %s", ctx["item_id"], exc
        )
        return False
    if queued is None:
        if not speech:
            return False
        # A second search can race the initial handoff. A pending job
        # must not spend an additional failed search attempt.
        q = SubtitleAutomationQueueEntry
        pending = q.query.filter_by(
            wanted_item_id=ctx["item_id"],
            file_path=ctx["file_path"],
            task_type=q.TASK_SIDECAR_TRANSLATE,
            target_language=ctx["item_lang"],
        ).first()
        if not pending or pending.state not in {"pending", "running"}:
            return False
    if speech:
        decision_log.step_skipped(
            "translate_fallback", "automatic transcription deferred to the translation worker"
        )
        return True
    decision_log.step_skipped("translate_fallback", "embedded source track queued for translation")
    return False


def _finalize_decision_log(item_id: int, result: dict, dry_run: bool) -> None:
    """Attach the outcome to the active decision log and persist it on the
    wanted row when no subtitle was downloaded.

    Successful downloads already carry their snapshot on the
    ``subtitle_downloads`` row (attached inside ``record_subtitle_download``);
    the wanted row is deleted in that path, so persistence here only matters
    for the not_found / failed / upgrade-rejected outcomes the user will ask
    "why?" about. Best-effort: never raises into the caller.
    """
    try:
        decision_log.set_outcome(
            result.get("status", ""),
            provider=result.get("provider"),
            reason=result.get("reason"),
            error=result.get("error"),
            output_path=result.get("output_path"),
        )
        if dry_run:
            return
        if result.get("status") in ("not_found", "failed", "skipped"):
            payload = decision_log.snapshot_json()
            if payload:
                from db.wanted import set_decision_log

                set_decision_log(item_id, payload)
    except Exception:  # noqa: BLE001 — logging must never break item processing
        logger.debug("Decision log persistence failed for wanted %d", item_id, exc_info=True)
