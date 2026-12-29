"""Shared embedded-subtitle extraction pipeline.

Single source of truth for the "extract every text-based subtitle stream
from a video container, then trash sidecars whose language is not in the
caller's keep-set" workflow. Two call sites:

  - routes/wanted/extract.py::_extract_embedded_sub
        (auto path — drained by services.subtitle_automation_runner every
        ~2 minutes and also reachable via the per-item REST endpoint)

  - routes/wanted/batch_probe.py::_process_probe_result
        (UI-driven Batch-Probe action)

Before this module both paths diverged: the auto path picked one "best"
stream and ignored the rest, while the UI path extracted everything and
did the non-target cleanup. Users with a Sonarr-managed library expected
"extract + only keep wanted languages" to be active everywhere — see
the user request that motivated this refactor.

Trash semantics: the cleanup is recoverable. Both the container-removal
backup (`remove_subtitle_streams`) and the sidecar trash
(`trash_non_target_sidecars`) write into ``remux_trash_dir`` (default
``.sublarr/trash`` under each media root) so nothing is hard-deleted.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

from flask import current_app

import remux
from config import get_settings
from db.activity import log_activity
from db.models.activity import EVENT_EXTRACT
from events import emit_event
from remux import RemuxError, remove_subtitle_streams, trash_non_target_sidecars
from services.background_tasks import submit_background
from services.cleanup_executors import _trash_path  # module-level so tests can patch it

logger = logging.getLogger(__name__)

# ISO-639 shape for container language tags (mirrors routes/tracks._LANG_RE).
_LANG_TAG_RE = re.compile(r"^[a-z]{2,3}(-[a-z]{2,4})?$")


# ---------------------------------------------------------------------------
# Public dataclass returned by extract_and_cleanup
# ---------------------------------------------------------------------------


@dataclass
class ExtractResult:
    """Outcome of a full extract-and-cleanup pass.

    ``primary_*`` fields describe the sidecar that the caller would treat
    as the "main" output (e.g. for DB updates). They prefer a target-lang
    sidecar over any other language; if the file lacked a target-lang
    track entirely they fall back to the first extracted track.
    ``primary_*`` is None when nothing was extracted (e.g. only image
    subtitle streams in the container — those are skipped).
    """

    any_extracted: bool
    extracted: list[dict]  # [{language, format, sub_index, output_path}, ...]
    primary_output_path: str | None
    primary_format: str | None
    primary_language: str | None
    sidecars_trashed: int


# ---------------------------------------------------------------------------
# Stream classification
# ---------------------------------------------------------------------------


# MTBB tags its "Full subtitles + honorifics" copy of the English track `enm`
# (Middle English). Extracted, it is a non-target sidecar and trashed at once
# (#138). Measured 2026-12-29: 17 of 17,125 files, each with an English track too.
_SKIPPED_LANG_TAGS = frozenset({"enm"})


def collect_subtitle_streams(probe_data: dict) -> list[dict]:
    """Return text-based subtitle streams from an ffprobe output dict.

    The result lists each stream once with both ``sub_index`` (0-based
    counter over subtitle streams only — used for sidecar naming) and
    ``stream_index`` (the global ffprobe index, required for
    container-removal). Image-based formats (PGS, VobSub) are skipped
    because mkvmerge cannot losslessly extract them as text sidecars.

    Honours ``Settings.embedded_allow_sdh`` — when False, SDH/CC/HI
    streams are dropped entirely so the cleanup pass never even sees
    them.

    ``kind`` is the track variant policy's classification (full | forced |
    sdh, see ``services.foreign_tracks.select.classify_track_or_none``;
    None when the stream cannot be classified). Only a "full" extraction is
    recorded as a genuine sidecar origin — an unclassifiable one is not.
    """
    from ass_probe import is_sdh_stream
    from services.foreign_tracks.select import classify_track_or_none

    allow_sdh = True
    try:
        allow_sdh = bool(getattr(get_settings(), "embedded_allow_sdh", True))
    except Exception:
        logger.debug("embedded_allow_sdh unavailable; assuming True")

    sub_streams: list[dict] = []
    sub_index = 0
    for stream in probe_data.get("streams", []):
        if stream.get("codec_type") != "subtitle":
            continue
        codec = stream.get("codec_name", "").lower()
        if codec in ("ass", "ssa"):
            fmt = "ass"
        elif codec in ("subrip", "srt", "mov_text", "webvtt", "text", "microdvd"):
            fmt = "srt"
        else:
            sub_index += 1
            continue  # PGS, VobSub, etc.
        sdh = is_sdh_stream(stream)
        if sdh and not allow_sdh:
            sub_index += 1
            continue
        lang = (stream.get("tags", {}).get("language", "und") or "und").lower()
        # The tag is interpolated into the sidecar output path — reject
        # anything that does not look like an ISO-639 code (path-traversal
        # defence, same rule as routes/tracks._safe_language).
        if not _LANG_TAG_RE.match(lang):
            lang = "und"
        if lang in _SKIPPED_LANG_TAGS:
            sub_index += 1
            continue
        sub_streams.append(
            {
                "sub_index": sub_index,
                "stream_index": stream.get("index"),
                "format": fmt,
                "language": lang,
                "is_sdh": sdh,
                "kind": classify_track_or_none(stream),
            }
        )
        sub_index += 1
    return sub_streams


# ---------------------------------------------------------------------------
# Per-stream extract
# ---------------------------------------------------------------------------


_SIDECAR_SAMPLE_BYTES = 65536


# Confidence the language detector must reach before an SRT is rejected for
# holding the wrong language. Same bar as the health checker's "high" tier.
_CONTENT_LANGUAGE_CONFIDENCE = 0.90


def _content_language_mismatch(raw: bytes, language: str) -> str | None:
    """Reason when an SRT's words are clearly the other of English/German.

    The script check cannot tell English from German (both Latin), which is how
    English dialogue sat under ``.de.srt`` for two months. The detector knows
    only these two languages, so any other tag is not judged. Text too short
    for a confident reading yields no claim.
    """
    from config_language_data import normalize_language_code
    from services.subtitle_health.checkers.language_mislabel import detect_content_language

    declared = normalize_language_code(language)
    if declared not in ("en", "de"):
        return None
    detected, confidence = detect_content_language(raw)
    if detected is None or detected == declared or confidence < _CONTENT_LANGUAGE_CONFIDENCE:
        return None
    return f"the text reads as {detected} ({confidence:.2f}), the name says {declared}"


def _sidecar_matches_tag(path: str, language: str, log_label: str) -> bool:
    """False when the sidecar's content contradicts the stream's language tag.

    Two checks: the script (Arabic under ``.de``) and, for SRT, the language of
    the words (English under ``.de``). Reads at most 64 KB. A file that cannot
    be read or decoded, or that holds too little text to judge, is trusted as
    before — the guard exists for the gross case, not to second-guess every file.
    """
    from subtitle_script import decode_sample, script_mismatch

    try:
        with open(path, "rb") as fh:
            raw = fh.read(_SIDECAR_SAMPLE_BYTES)
    except OSError as exc:
        logger.debug("[%s]: could not read %s for the content check: %s", log_label, path, exc)
        return True
    reason = script_mismatch(decode_sample(raw), language)
    if reason is None and path.lower().endswith(".srt"):
        reason = _content_language_mismatch(raw, language)
    if reason is None:
        return True
    logger.warning(
        "[%s]: %s does not hold what its name says (%s) — not adopting it as the %s track",
        log_label,
        path,
        reason,
        language,
    )
    return False


def _full_ass_sidecar_for(file_path: str, language: str) -> str | None:
    """An .ass next to ``file_path`` named with any code of ``language`` and no modifier.

    ``Show.de.ass``, ``Show.ger.ass`` and ``Show.deu.ass`` all qualify for
    "ger"; ``Show.de.forced.ass`` does not — a forced-only file is no full
    subtitle.
    """
    import glob

    from config_language_data import normalize_language_code

    base = os.path.splitext(file_path)[0]
    wanted = normalize_language_code(language)
    for candidate in sorted(glob.glob(f"{glob.escape(base)}.*.ass")):
        tokens = candidate[len(base) + 1 : -len(".ass")].split(".")
        if (
            len(tokens) == 1
            and normalize_language_code(tokens[0]) == wanted
            and _has_dialogue(candidate)
        ):
            return candidate
    return None


def _finish_extracted_sidecar(
    path: str, settings, series_key: int | None, instance_name: str | None = None
) -> None:
    """Repair, then process one freshly extracted sidecar. Never raises.

    Repair fixes BOM, newlines, invalid decimals, overlapping cues and
    encoding mis-detection (plan B5, opt-outable); it writes through a temp
    file and ``os.replace`` (audit Gemini-2026-05-09 R4). Processing is the
    same as for a download: an extracted CC track kept its markers
    (prod 2026-10-30, Slime S02E20).
    """
    try:
        if getattr(settings, "enable_subtitle_repair", True):
            _repair_sidecar_file(path)
    except Exception as exc:
        logger.warning("subtitle_repair on embedded extract skipped for %s: %s", path, exc)

    from services.processing_pipeline import process_new_sidecar

    process_new_sidecar(path, series_key=series_key, instance_name=instance_name)


def _has_dialogue(path: str) -> bool:
    """True when the file holds at least one subtitle line.

    Name alone is not coverage: a zero-byte or header-only ``.de.ass`` would
    otherwise stop a perfectly good German track from being extracted
    (cold review, 2026-09-17).
    """
    from subtitle_content import has_subtitle_lines

    return has_subtitle_lines(path)


def _sparse_full_track(path: str, video_path: str, stream_info: dict) -> str | None:
    """Why a track extracted as the full subtitle is signs only, or None.

    Forced and signs tracks are sparse by nature and not judged. Without a
    known video length there is no verdict (see ``sparse_sidecar_reason``).
    """
    if stream_info.get("kind", "full") != "full":
        return None
    from subtitle_dialogue import sparse_sidecar_reason

    return sparse_sidecar_reason(path, video_path)


def _quarantine_mislabelled_sidecar(path: str, log_label: str) -> None:
    """Move a sidecar whose content contradicts its name into the trash.

    Recoverable like every other trash move. If the move fails the file stays
    and the caller extracts over it, which is the same end state.
    """
    if _trash_path(path):
        logger.info("[%s]: trashed mislabelled sidecar %s", log_label, path)
    else:
        logger.warning("[%s]: could not trash mislabelled sidecar %s", log_label, path)


def split_streams_by_keep_langs(
    sub_streams: list[dict], keep_langs: set[str]
) -> tuple[list[dict], list[dict]]:
    """Split text streams into (worth extracting, foreign).

    A stream is worth extracting when its language is in ``keep_langs`` or
    when its tag cannot be classified (``und``, ``enm``, …) — an unknown tag
    might be the track the user wants, and the trash step keeps such sidecars
    for the same reason. An empty ``keep_langs`` means "no opinion" and keeps
    every stream, matching the empty-set no-op everywhere else in this module.

    Before this split every text track was extracted and the foreign ones
    trashed afterwards. On one Blu-ray remux that was thirteen full reads of a
    7.7 GB file per pass, and because the nightly cleanup emptied the trash's
    evidence, the next pass did it all again: 4 152 extract passes in one prod
    day, 3 136 sidecars trashed. In the hours between extract and cleanup the
    search found the Vietnamese sidecar and translated it into German.
    """
    if not keep_langs:
        return list(sub_streams), []

    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code

    wanted: list[dict] = []
    foreign: list[dict] = []
    for stream in sub_streams:
        raw = (stream.get("language") or "und").lower()
        if raw not in _REVERSE_LANGUAGE_TAGS or normalize_language_code(raw) in keep_langs:
            wanted.append(stream)
        else:
            foreign.append(stream)
    return wanted, foreign


def _record_extraction(video_path: str, language: str, fmt: str) -> None:
    """Record an extracted sidecar's origin (source="extraction").

    Recorded in ``sidecar_origins``, NOT ``subtitle_downloads`` (owner ruling
    2026-09-25): the latter backs dashboard counts, average score, usage
    stats and history — thousands of extraction rows a day would skew every
    one of them. The track variant policy only trusts sidecars with an
    origin record; an extraction without one could never make its embedded
    twin redundant.

    ``language`` is stored as the 2-letter code the real-sidecar lookup
    queries by (``normalize_language_code``) — the raw container tag
    ("ger") would never be found.
    """
    try:
        from datetime import UTC, datetime

        from config_language_data import normalize_language_code
        from db.models.providers import SidecarOrigin
        from extensions import db

        db.session.add(
            SidecarOrigin(
                video_path=video_path,
                language=normalize_language_code(language) or language,
                origin="extraction",
                recorded_at=datetime.now(UTC),
            )
        )
        db.session.commit()
    except Exception as exc:
        try:
            from extensions import db as _db

            _db.session.rollback()
        except Exception:
            logger.debug(
                "Could not roll back the DB session after a failed hash registration", exc_info=True
            )
        # Bookkeeping only — never fail the extraction over it, but a
        # warning (not debug) so a persistently broken write is visible.
        logger.warning("extraction origin record failed for %s: %s", video_path, exc)


def extract_streams(
    file_path: str,
    sub_streams: list[dict],
    *,
    log_label: str = "extractor",
) -> tuple[bool, list[tuple[int, int]], list[dict]]:
    """Extract ``sub_streams`` from ``file_path`` to sidecar files.

    Returns a tuple ``(any_extracted, streams_to_remove, extracted)``:
        any_extracted        True when at least one sidecar exists on disk
                             after this call (either freshly written or
                             pre-existing from an earlier run).
        streams_to_remove    list of (global_stream_index, sub_index)
                             tuples to feed back into
                             ``remove_streams_from_container``. Contains
                             ONLY streams that were freshly extracted in
                             this pass — a stream whose sidecar already
                             existed, or that was skipped as a duplicate,
                             is never a removal candidate (issue #159:
                             repeat runs kept remuxing, and duplicate
                             (lang, fmt) tracks — e.g. anime "Full" +
                             "Signs" both tagged eng — were removed
                             without ever being extracted).
        extracted            list of dicts {language, format, sub_index,
                             output_path} describing every sidecar that
                             ended up on disk — used by callers to decide
                             which one is "primary".

    Duplicate (lang, fmt) combinations are collapsed: only the first
    occurrence is extracted; the rest stay in the container untouched.
    """
    from ass_utils import (
        extract_subtitle_stream,
        get_legacy_subtitle_stream_output_path,
        get_subtitle_stream_output_path,
    )

    any_extracted = False
    streams_to_remove: list[tuple[int, int]] = []
    extracted: list[dict] = []
    seen_lang_fmt: set[tuple[str, str]] = set()

    # Full tracks first: the first track of a (lang, fmt) takes the sidecar
    # name, and a forced track in front of the full one took it (#147).
    for stream_info in sorted(sub_streams, key=lambda s: s.get("kind") == "forced"):
        lang_fmt = (stream_info["language"], stream_info["format"])
        out = get_subtitle_stream_output_path(file_path, stream_info)
        # A sidecar on disk under this stream's name is only "already
        # extracted" if its letters agree with the tag. Prod 2026-08-30: a
        # spring-2026 extractor had written the first foreign track under the
        # target-language name, and the name alone made the pipeline report an
        # ARABIC ``.de.srt`` as the German output on every pass for a week.
        # A rejected file is moved to the trash; if that move fails it is
        # overwritten by the fresh extract below — it is never adopted.
        adopt = False
        if os.path.exists(out):
            if _sidecar_matches_tag(out, stream_info["language"], log_label):
                adopt = True
            else:
                _quarantine_mislabelled_sidecar(out, log_label)
        if not adopt:
            # A sidecar written before the code was canonicalised carries the
            # raw container tag. Accept it as-is: re-extracting under the new
            # name would put the same track on disk twice.
            legacy = get_legacy_subtitle_stream_output_path(file_path, stream_info)
            if legacy != out and os.path.exists(legacy):
                if _sidecar_matches_tag(legacy, stream_info["language"], log_label):
                    out = legacy
                    adopt = True
                else:
                    _quarantine_mislabelled_sidecar(legacy, log_label)
        if not adopt and stream_info["format"] == "srt":
            # An .ass for this language already covers it. Extracting the srt
            # track beside it only feeds the "keep ass" format rule: prod
            # re-extracted and trashed the same .de.srt every other day. The .ass
            # may carry any alias of the code (.ger.ass, .deu.ass — VM test of
            # rc.2 still re-extracted next to those).
            ass_sidecar = _full_ass_sidecar_for(file_path, stream_info["language"])
            if ass_sidecar and _sidecar_matches_tag(
                ass_sidecar, stream_info["language"], log_label
            ):
                out = ass_sidecar
                adopt = True

        if adopt:
            # Sidecar already on disk from an earlier run — nothing was
            # extracted now, so the stream must NOT become a removal
            # candidate (a repeat run would otherwise remux the container
            # again and again).
            any_extracted = True
            if lang_fmt not in seen_lang_fmt:
                extracted.append(
                    {
                        "language": stream_info["language"],
                        # The adopted file's own format — an .ass may cover an srt track
                        "format": os.path.splitext(out)[1].lstrip(".").lower(),
                        "sub_index": stream_info["sub_index"],
                        "output_path": out,
                    }
                )
                seen_lang_fmt.add(lang_fmt)
            continue

        if lang_fmt in seen_lang_fmt:
            # Duplicate (lang, fmt): this stream's content is NOT in the
            # sidecar written for the first occurrence (distinct tracks —
            # e.g. "Full Dialogue" vs "Signs & Songs" — collapse to the
            # same output path). It stays in the container.
            continue

        try:
            extract_subtitle_stream(file_path, stream_info, out)
            logger.info(
                "[%s]: extracted %s → %s",
                log_label,
                stream_info["language"],
                out,
            )
            if stream_info["format"] == "srt" and not _sidecar_matches_tag(
                out, stream_info["language"], log_label
            ):
                # The container's tag lied (or the wrong stream was mapped):
                # never leave the result under the target-language name, and
                # keep the stream so nothing is lost with it.
                _quarantine_mislabelled_sidecar(out, log_label)
                continue
            sparse = _sparse_full_track(out, file_path, stream_info)
            if sparse:
                # A "full" track of title cards and credits (prod 2026-11-08,
                # Hell's Paradise: 8 lines for 24 minutes). Under the full
                # name it would count as the subtitle; the stream stays.
                logger.warning(
                    "[%s]: %s holds no full subtitle (%s) — not keeping it as the %s track",
                    log_label,
                    out,
                    sparse,
                    stream_info["language"],
                )
                _quarantine_mislabelled_sidecar(out, log_label)
                continue
            if stream_info.get("kind") == "full":
                # Only a full dialogue track is a genuine main sidecar: a
                # signs/forced/SDH extraction must never make the full
                # embedded track look redundant under policy B.
                _record_extraction(file_path, stream_info["language"], stream_info["format"])
            any_extracted = True
            seen_lang_fmt.add(lang_fmt)
            extracted.append(
                {
                    "language": stream_info["language"],
                    "format": stream_info["format"],
                    "sub_index": stream_info["sub_index"],
                    "output_path": out,
                }
            )
            if stream_info.get("stream_index") is not None:
                streams_to_remove.append((stream_info["stream_index"], stream_info["sub_index"]))
        except Exception as sub_exc:
            logger.warning(
                "[%s]: stream %d extract failed: %s",
                log_label,
                stream_info["sub_index"],
                sub_exc,
            )

    return any_extracted, streams_to_remove, extracted


# ---------------------------------------------------------------------------
# Container cleanup
# ---------------------------------------------------------------------------


def filter_streams_safe_to_remove(
    sub_streams: list[dict],
    streams_to_remove: list[tuple[int, int]],
    keep_langs: set[str],
) -> list[tuple[int, int]]:
    """Drop removal candidates whose language must be kept.

    Defence in depth for the container rewrite (issue #159: the eng target
    stream was remuxed out along with everything else):

      - A stream whose ``normalize_language_code(language)`` is in
        ``keep_langs`` is never removed.
      - Unknown/``und`` tags are treated as KEEP (cannot prove they are
        disposable).
      - An empty ``keep_langs`` removes NOTHING — mirrors the
        "empty target set → no-op" guard in
        ``remux.remove_foreign_subtitle_streams``: never strip blind.
    """
    if not streams_to_remove:
        return []
    if not keep_langs:
        return []

    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code

    lang_by_stream_index = {
        s.get("stream_index"): (s.get("language") or "und") for s in sub_streams
    }
    safe: list[tuple[int, int]] = []
    for stream_index, sub_index in streams_to_remove:
        raw = (lang_by_stream_index.get(stream_index) or "und").lower()
        if raw not in _REVERSE_LANGUAGE_TAGS:
            # Unknown or und tag — cannot prove it is disposable, keep it.
            continue
        if normalize_language_code(raw) in keep_langs:
            continue
        safe.append((stream_index, sub_index))
    return safe


def probe_for_removal(file_path: str) -> tuple[dict, remux.FileIdentity]:
    """Bind the stream indices to the exact file probed, including batch jobs."""
    identity = remux.file_identity(file_path)
    data = remux.get_media_streams(file_path, use_cache=False)
    if remux.file_identity(file_path) != identity:
        raise RemuxError("Video changed during subtitle probe")
    return data, identity


def remove_streams_from_container(
    file_path: str,
    streams_to_remove: list[tuple[int, int]],
    *,
    expected_identity: remux.FileIdentity,
    log_label: str = "extractor",
) -> None:
    """Remove all extracted subtitle streams from the video container.

    Uses ``remux.remove_subtitle_streams`` which writes a backup into the
    configured ``remux_trash_dir`` before rewriting the container, so the
    operation is reversible if the caller (or the user via the trash UI)
    needs to roll back.
    """
    if not streams_to_remove:
        return
    try:
        settings = get_settings()
        bak = remove_subtitle_streams(
            video_path=file_path,
            streams=streams_to_remove,
            expected_identity=expected_identity,
            use_reflink=getattr(settings, "remux_use_reflink", True),
            trash_dir=getattr(settings, "remux_trash_dir", ".sublarr"),
        )
        if bak is None:
            # Hardlink policy refused the rewrite (already logged in remux).
            return
        logger.info(
            "[%s]: removed %d stream(s) from container (backup: %s)",
            log_label,
            len(streams_to_remove),
            bak,
        )
    except Exception as remux_exc:
        # A replacement must not inherit cleanup decisions for the old video.
        if remux.file_identity(file_path) != expected_identity:
            raise RemuxError("Video changed during subtitle extraction") from remux_exc
        logger.warning(
            "[%s]: container removal failed: %s",
            log_label,
            remux_exc,
        )


# ---------------------------------------------------------------------------
# Sidecar trash (non-target)
# ---------------------------------------------------------------------------


def trash_unwanted_sidecars(
    file_path: str,
    keep_langs: set[str],
    *,
    log_label: str = "extractor",
) -> int:
    """Move sidecars whose language is not in ``keep_langs`` into the trash.

    Returns the number of files moved. ``trash_non_target_sidecars``
    refuses to delete ambiguous tags (``und``, anything not in the lookup
    table) so the caller does not need to defend against false positives.
    Errors are caught and logged — sidecar cleanup must never break
    extraction.
    """
    if not keep_langs:
        return 0
    try:
        from services.foreign_tracks.sidecars import sweep_kept_languages

        # A sidecar the stream sweep wrote for a language outside the profile is, once
        # the sweep took the track out of the container, the only copy of that track.
        # When the lookup fails nothing is trashed (the except below).
        keep_langs = set(keep_langs) | sweep_kept_languages(file_path)
        settings = get_settings()
        trashed = trash_non_target_sidecars(
            video_path=file_path,
            keep_langs=keep_langs,
            trash_dir=getattr(settings, "remux_trash_dir", ".sublarr"),
        )
        if trashed:
            logger.info(
                "[%s]: trashed %d non-target sidecar(s) (keep=%s)",
                log_label,
                len(trashed),
                sorted(keep_langs),
            )
        return len(trashed)
    except Exception as cleanup_exc:
        logger.warning(
            "[%s]: sidecar cleanup failed: %s",
            log_label,
            cleanup_exc,
        )
        return 0


# ---------------------------------------------------------------------------
# Going-forward signs purge
# ---------------------------------------------------------------------------


def purge_signs_after_extract(
    video_path: str,
    *,
    log_label: str = "extractor",
    extracted_paths: list[str] | None = None,
) -> int:
    """Trash freshly-extracted sidecars that classify as signs/forced/songs.

    Runs the same SignsRemovalLevel classifier as the library-wide cleanup rule
    (services.cleanup_signs) so newly extracted sidecars do not re-accumulate
    after the retroactive sweep.

    ``extracted_paths`` limits the purge to the sidecars THIS pass produced.
    Without it the purge globbed every sidecar next to the video — including
    pre-existing, hand-downloaded files (e.g. a user's ``.de.forced.srt``),
    which were trashed as collateral of an unrelated extract. The last-sub
    guard still counts ALL sidecars on disk so it stays correct.

    Last-sub guard: a sidecar is never trashed if it would leave the
    (video_base, canonical_lang) pair with zero subtitles on disk.

    Stable-file guard: intentionally omitted.  Extracted files are already
    closed by the time this runs — there is no write-race to protect against.

    Returns the number of sidecars trashed.
    """
    import glob as _glob

    # Late imports so ``patch("config.get_settings", ...)`` works in tests and
    # so the heavy subtitle-signs deps load only when actually needed.
    from config import get_settings as _get_settings
    from remux import _SIDECAR_EXTS
    from services.cleanup_executors import _classify_sidecar
    from services.subtitle_signs import SignsRemovalLevel, classify_sidecar, is_removable

    try:
        settings = _get_settings()
        level = SignsRemovalLevel.from_str(getattr(settings, "cleanup_signs_removal_level", "off"))
    except Exception:
        return 0

    if level is SignsRemovalLevel.OFF:
        return 0

    use_density = level is SignsRemovalLevel.SIGNS_FORCED_SONGS
    video_base = os.path.splitext(video_path)[0]

    # Enumerate all sidecars belonging to this video (same glob pattern used
    # by trash_non_target_sidecars in remux) — needed for the last-sub guard
    # even when the purge itself is scoped to extracted_paths.
    all_sidecars: list[str] = []
    for ext in _SIDECAR_EXTS:
        all_sidecars.extend(_glob.glob(f"{_glob.escape(video_base)}.*{ext}"))

    if extracted_paths is not None:
        extracted_set = {os.path.abspath(p) for p in extracted_paths}
        candidates = [p for p in all_sidecars if os.path.abspath(p) in extracted_set]
    else:
        candidates = all_sidecars

    if not candidates:
        return 0

    # Build per-(video_base, canonical_lang) counts for the last-sub guard.
    # Modifier is excluded intentionally: a .signs. sidecar and its
    # full-dialogue peer share the same bucket so the guard correctly permits
    # removing the signs file when a full one exists.
    def _guard_key(path: str) -> tuple:
        cl = _classify_sidecar(path)
        if cl is None:
            return (path,)
        vb, lang, _mod = cl
        return (vb, lang)

    per_key: dict[tuple, int] = {}
    for p in all_sidecars:
        key = _guard_key(p)
        per_key[key] = per_key.get(key, 0) + 1

    trashed = 0
    for path in candidates:
        try:
            subtype = classify_sidecar(path, use_density=use_density)
        except Exception as exc:
            logger.debug("[%s]: signs purge: classify failed for %s: %s", log_label, path, exc)
            continue
        if not is_removable(subtype, level):
            continue
        key = _guard_key(path)
        if per_key.get(key, 0) <= 1:
            logger.info("[%s]: signs purge: last-sub guard kept %s", log_label, path)
            continue
        if _trash_path(path):
            trashed += 1
            per_key[key] -= 1
            logger.info("[%s]: signs purge: trashed %s (%s)", log_label, path, subtype)
        else:
            logger.warning("[%s]: signs purge: could not trash %s", log_label, path)

    return trashed


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def _pick_primary(
    extracted: list[dict],
    target_language: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Return (output_path, format, language) for the "primary" sidecar.

    Prefers a sidecar whose language matches ``target_language``; falls
    back to the first sidecar in the list if none match. ``ass`` wins
    over ``srt`` when both languages match (.ass plays better with
    advanced styling).

    Matching is canonical-code equality, not prefix comparison: the old
    ``startswith(target[:2])`` missed "ger" for target "de" (picking a
    random first track as primary) and false-matched "est" (Estonian)
    for target "es".
    """
    if not extracted:
        return None, None, None

    from config_language_data import normalize_language_code

    target_lc = normalize_language_code((target_language or "").lower()) or None
    if target_lc:
        target_matches = [
            e for e in extracted if normalize_language_code(e["language"]) == target_lc
        ]
        if target_matches:
            ass_first = sorted(target_matches, key=lambda e: 0 if e["format"] == "ass" else 1)
            chosen = ass_first[0]
            return chosen["output_path"], chosen["format"], chosen["language"]

    chosen = extracted[0]
    return chosen["output_path"], chosen["format"], chosen["language"]


def extract_and_cleanup(
    file_path: str,
    probe_data: dict | None,
    keep_langs: set[str],
    *,
    target_language: str | None = None,
    log_label: str = "extractor",
    remove_from_container: bool = False,
) -> ExtractResult:
    """Run the full extract-and-cleanup pipeline against a container.

    Pipeline:
      1. Classify every text-based subtitle stream
      2. Extract the ones whose language is in ``keep_langs`` (or cannot be
         classified) to sidecars, skipping duplicates. Foreign tracks stay
         in the container untouched — see ``split_streams_by_keep_langs``.
      3. Only when ``remove_from_container`` is True: remove the freshly
         extracted streams and the foreign tracks skipped in step 2 from
         the container in one mkvmerge pass (with backup into
         ``remux_trash_dir``). Streams whose language is in ``keep_langs``
         or cannot be classified are never removed, and an empty
         ``keep_langs`` removes nothing (see ``filter_streams_safe_to_remove``).
      4. Trash sidecars on disk whose language is not in ``keep_langs``

    Args:
        file_path: Absolute path to the video file.
        probe_data: Optional pre-computed probe. Container rewrites always
            select their streams from a fresh, identity-bound probe.
        keep_langs: Normalised ISO 639-1 language codes to retain (e.g.
            the profile's target_languages, plus source_language when
            auto-translation is enabled). Decides what gets extracted and
            what gets trashed. Empty set → extract everything, trash nothing.
        target_language: Optional hint for which language the caller
            considers "primary". Used solely to pick the
            ``primary_output_path``/``primary_format``/``primary_language``
            return values; does not affect what gets extracted or
            trashed.
        log_label: Tag prepended to log lines so each call site is
            identifiable in production logs.
        remove_from_container: Opt-in for the container rewrite (step 3).
            Defaults to False — issue #159: the rewrite used to be an
            unconditional side effect of extraction, stripping streams
            (including target-language ones) from users who never asked
            for it and breaking *arr hardlinks.

    Returns:
        ExtractResult — see dataclass docstring.
    """
    from ass_utils import get_media_streams

    identity = None
    if remove_from_container:
        probe_data, identity = probe_for_removal(file_path)
    elif probe_data is None:
        probe_data = get_media_streams(file_path, use_cache=True)
    sub_streams = collect_subtitle_streams(probe_data)
    if not sub_streams:
        return ExtractResult(
            any_extracted=False,
            extracted=[],
            primary_output_path=None,
            primary_format=None,
            primary_language=None,
            sidecars_trashed=0,
        )

    wanted_streams, foreign_streams = split_streams_by_keep_langs(sub_streams, keep_langs)
    if foreign_streams:
        logger.debug(
            "[%s]: leaving %d foreign track(s) in the container (%s)",
            log_label,
            len(foreign_streams),
            ",".join(sorted({s["language"] for s in foreign_streams})),
        )

    any_extracted, streams_to_remove, extracted = extract_streams(
        file_path, wanted_streams, log_label=log_label
    )

    if identity is not None:
        # The opt-in used to strip foreign tracks by extracting them first and
        # trashing the sidecar. They are no longer extracted, so they are named
        # here directly — otherwise the setting would silently stop doing the
        # one thing it does. Issue #159's contract still holds for everything
        # else: a kept or unknown track is only a candidate when it was
        # freshly extracted, and ``filter_streams_safe_to_remove`` never lets
        # a kept or unknown track through. The container backup in the trash
        # dir is what makes the strip recoverable, exactly as before.
        candidates = list(streams_to_remove) + [
            (s["stream_index"], s["sub_index"])
            for s in foreign_streams
            if s.get("stream_index") is not None
        ]
        safe_to_remove = filter_streams_safe_to_remove(sub_streams, candidates, keep_langs)
        if remux.file_identity(file_path) != identity:
            raise RemuxError("Video changed during subtitle extraction")
        remove_streams_from_container(
            file_path, safe_to_remove, expected_identity=identity, log_label=log_label
        )
    elif streams_to_remove:
        logger.debug(
            "[%s]: container removal disabled — keeping %d extracted stream(s) in %s",
            log_label,
            len(streams_to_remove),
            file_path,
        )

    sidecars_trashed = 0
    if any_extracted and keep_langs:
        sidecars_trashed = trash_unwanted_sidecars(file_path, keep_langs, log_label=log_label)

    # Going-forward signs purge: trash signs/forced/songs sidecars produced by
    # this extract pass so the library does not re-accumulate them after the
    # retroactive sweep (Task 9). Scoped to this pass's output — pre-existing
    # sidecars (e.g. hand-downloaded forced subs) are not purge fodder.
    if any_extracted:
        sidecars_trashed += purge_signs_after_extract(
            file_path,
            log_label=log_label,
            extracted_paths=[e["output_path"] for e in extracted],
        )

    primary_output_path, primary_format, primary_language = _pick_primary(
        extracted, target_language
    )

    return ExtractResult(
        any_extracted=any_extracted,
        extracted=extracted,
        primary_output_path=primary_output_path,
        primary_format=primary_format,
        primary_language=primary_language,
        sidecars_trashed=sidecars_trashed,
    )


# ---------------------------------------------------------------------------
# Wanted-item extraction entry point (moved from routes/wanted/extract.py)
# ---------------------------------------------------------------------------


def _repair_sidecar_file(output_path: str) -> bool:
    """Run subtitle_repair over a freshly extracted sidecar; return True if rewritten.

    Fixes BOM, newlines, invalid decimals, overlapping cues and encoding
    mis-detection. The rewrite is atomic (Audit Gemini-2026-05-09 R4) and goes
    through utils.atomic_write, which keeps the file readable by the media
    server — the earlier hand-rolled mkstemp swap left it 0600.
    """
    from pathlib import Path

    from subtitle_repair import repair_bytes
    from utils.atomic_write import atomic_write_bytes

    path = Path(output_path)
    data = path.read_bytes()
    repaired = repair_bytes(data, fmt=path.suffix.lstrip(".") or "srt")
    if repaired == data:
        return False
    atomic_write_bytes(output_path, repaired)
    return True


def validate_extract_target(file_path: str) -> str | None:
    """Defence-in-depth boundary check on a wanted-item file_path before we
    fork ffmpeg/mkvmerge against it.

    Audit E1-1: the scanner historically wrote arbitrary paths into
    ``wanted_items.file_path`` (the standalone S0-2 fix closed that for
    new rows but legacy data may persist). Refusing extraction against
    a path that escapes ``settings.media_path`` keeps an attacker-
    controlled DB row from steering ffmpeg at ``/etc/anything``.
    Returns an error message string when the path is unsafe, None when
    extraction may proceed.
    """
    try:
        from config import get_settings as _get_settings
        from security_utils import is_safe_path

        media_path = getattr(_get_settings(), "media_path", "")
    except Exception:
        return None  # Settings not available; trust caller (test harness).
    if not media_path:
        return None
    if not is_safe_path(file_path, media_path):
        logger.warning(
            "extract: refusing path outside media_path: %s (media_path=%s)",
            file_path,
            media_path,
        )
        return "file_path is outside the configured media_path"
    return None


def check_wanted_file(item: dict, file_path: str) -> None:
    """A queued wanted ID may have been reused for a different file."""
    if item.get("file_path") and item["file_path"] != file_path:
        raise FileNotFoundError("Wanted item no longer belongs to the queued file")


def extract_embedded_sub(
    item_id: int,
    file_path: str,
    auto_translate: bool = False,
    *,
    remove_from_container: bool | None = None,
) -> dict:
    """Extract embedded subtitles for a wanted item.

    Callable from outside a Flask request context (e.g. from the scanner).
    Returns a result dict with keys: status, output_path, format, language.
    Raises on hard errors; caller is responsible for exception handling.

    Moved here from ``routes/wanted/extract.py::_extract_embedded_sub``
    (2026-07-02) so services no longer import from the routes layer; the
    old name remains there as a delegating compat shim.

    Behaviour (rev. with shared embedded_extractor pipeline):
      - Extracts EVERY text-based subtitle stream the container offers,
        not just the "best" one. Image subtitles (PGS/VobSub) are skipped.
      - Container stream removal is OPT-IN (issue #159): only when
        ``embedded_extract_remove_from_container`` is enabled (or the
        caller passes ``remove_from_container=True``) are freshly
        extracted streams remuxed out — with a backup in
        ``remux_trash_dir``, and never streams in the keep-languages set.
      - Trashes any sidecar whose language is not in the wanted item's
        profile target_languages — also into ``remux_trash_dir``.
      - Returns the "primary" sidecar (the target-lang match, falling
        back to the first extracted file) so existing callers keep
        receiving a single output_path/format/language.

    Args:
        item_id: ID of the wanted item.
        file_path: Absolute path to the media file.
        auto_translate: If True, trigger translation of the primary
            extracted SRT after extraction. Translation is opt-in
            (off by default); the scheduler-driven drain passes
            False so it stays manual.
        remove_from_container: Tri-state opt-in for the container rewrite.
            None (default) resolves to the
            ``embedded_extract_remove_from_container`` setting.
    """
    # Lazy imports below are intentional: tests patch these at their source
    # modules (e.g. ``patch("ass_utils.get_media_streams")``,
    # ``patch("config.get_settings")``) and rely on call-time resolution.
    from config import get_settings as _get_settings
    from db.wanted import get_wanted_item, update_existing_sub, update_wanted_status

    settings = _get_settings()

    item = get_wanted_item(item_id)
    if not item:
        # FileNotFoundError, not ValueError: the drain worker treats it as
        # terminal (same contract as _translate_sidecar), while ValueError
        # kept 25 rows for deleted items cycling the backoff ladder daily.
        # The single-item route maps both to 404 and pre-checks the item
        # itself, so nothing user-facing changes.
        raise FileNotFoundError(f"Wanted item {item_id} no longer exists")

    check_wanted_file(item, file_path)
    from services.standalone_library import wanted_item_path_refusal

    refusal = wanted_item_path_refusal({**item, "file_path": file_path or item.get("file_path")})
    if refusal:
        raise ValueError(refusal)

    if not file_path or not os.path.exists(file_path):
        raise FileNotFoundError(f"Media file not found: {file_path}")

    boundary_err = validate_extract_target(file_path)
    if boundary_err:
        raise ValueError(boundary_err)

    if not file_path.lower().endswith((".mkv", ".mp4", ".m4v")):
        raise ValueError(f"File is not a video container (MKV/MP4): {file_path}")

    target_language = item.get("target_language") or settings.target_language

    # Resolve which languages the per-series / per-movie profile asks
    # us to keep. Sidecars in other languages get moved to the trash dir
    # after the extract pass so the user only retains what they want —
    # everything is recoverable via the trash UI.
    profile = resolve_profile_for_item(item, settings)
    keep_langs = compute_keep_langs(profile, settings)

    if remove_from_container is None:
        remove_from_container = bool(
            getattr(settings, "embedded_extract_remove_from_container", False)
        )

    result = extract_and_cleanup(
        file_path=file_path,
        probe_data=None,
        keep_langs=keep_langs,
        target_language=target_language,
        log_label=f"auto-extract item {item_id}",
        remove_from_container=remove_from_container,
    )

    if not result.any_extracted or result.primary_output_path is None:
        raise LookupError(f"No suitable subtitle stream found in {file_path}")

    output_path = result.primary_output_path
    primary_format = result.primary_format or "srt"

    # Every sidecar this pass wrote gets the same finish — not only the
    # primary one (#61 A24) — with the item's own series key, standalone
    # series included (#61 A25).
    from services.media_ids import series_key_for_item

    series_key = series_key_for_item(item)
    written = [e["output_path"] for e in result.extracted if e.get("output_path")]
    for path in dict.fromkeys([output_path, *written]):
        _finish_extracted_sidecar(path, settings, series_key, item.get("instance_name"))

    # Mark item as extracted — keep visible in Wanted for user-initiated cleanup/translate
    update_existing_sub(item_id, primary_format)
    update_wanted_status(item_id, "extracted")
    emit_event(
        "wanted_item_processed",
        {
            "wanted_id": item_id,
            "status": "extracted",
            "output_path": output_path,
            "source": "embedded",
            "extracted_count": len(result.extracted),
            "sidecars_trashed": result.sidecars_trashed,
        },
    )

    log_activity(
        EVENT_EXTRACT,
        file_path=str(file_path),
        status="success",
        details={
            "format": primary_format,
            "output_path": output_path,
            "wanted_id": item_id,
            "extracted_count": len(result.extracted),
            "sidecars_trashed": result.sidecars_trashed,
        },
    )

    if auto_translate and primary_format == "srt":
        # Audit C2-3: the worker reads the language profile and writes
        # translation_events via the SQLAlchemy session, so it MUST run
        # inside an app context. The previous version raised
        # ``RuntimeError: Working outside of application context`` which
        # got caught by the catch-all and silently dropped the
        # translation. Capture the current app once on the request
        # thread, then push an app context inside the worker.
        try:
            from translator import Translator

            try:
                _captured_app = current_app._get_current_object()
            except RuntimeError:
                _captured_app = None  # invoked outside a request (scanner)

            def _translate_async():
                ctx = _captured_app.app_context() if _captured_app is not None else None
                try:
                    if ctx is not None:
                        ctx.push()
                    translator = Translator()
                    translator.translate_file(output_path, target_language=target_language)
                    # The translated sidecar now exists — the synchronous
                    # combine below ran at extract time when the target language
                    # was still missing, so re-fire it here (V1.6 #1 auto-combine
                    # after auto-translate). maybe_auto_combine never raises.
                    from services.combine_service import maybe_auto_combine

                    maybe_auto_combine(str(file_path), profile=profile)
                except Exception as _exc:
                    logger.warning("[Auto-Translate] Failed for item %d: %s", item_id, _exc)
                finally:
                    if ctx is not None:
                        try:
                            ctx.pop()
                        except Exception:
                            logger.debug(
                                "Could not pop the Flask app context after auto-translate",
                                exc_info=True,
                            )

            submit_background(_translate_async)
        except Exception as exc:
            logger.warning(
                "[Auto-Translate] Could not start translation thread for item %d: %s", item_id, exc
            )

    # Automatic per-profile combine (V1.6 #1): if this profile enables combine
    # and every target-language sidecar now exists, compose the combined file.
    # Best-effort — maybe_auto_combine never raises, but keep the call guarded.
    try:
        from services.combine_service import maybe_auto_combine

        maybe_auto_combine(str(file_path), profile=profile)
    except Exception as _combine_err:  # pragma: no cover - defensive
        logger.debug("auto-combine after extract skipped for %s: %s", file_path, _combine_err)

    return {
        "status": "extracted",
        "output_path": output_path,
        "format": primary_format,
        "language": result.primary_language or "",
        "extracted_count": len(result.extracted),
        "sidecars_trashed": result.sidecars_trashed,
    }


# ---------------------------------------------------------------------------
# Profile resolution helper (shared with batch_probe)
# ---------------------------------------------------------------------------


def resolve_profile_for_item(item: dict, settings, *, strict: bool = False) -> dict:
    """Return the language profile that governs a wanted item.

    Preference order:
      1. Per-series profile (for episodes) via get_series_profile
      2. Per-movie profile (for movies) via get_movie_profile
      3. Default profile

    The result always has ``target_languages`` populated so callers can
    treat it as a simple dict without defensive ``get`` calls.

    ``strict`` re-raises a failed series/movie lookup instead of falling back
    to the default profile — for the foreign-track cleanup, where a narrower
    default keep-set would strip the title's own languages irreversibly.
    """
    from db.profiles import get_default_profile, get_profile_for_item

    try:
        # Sonarr/Radarr ids, or the owner key of a standalone series/movie.
        profile = get_profile_for_item(item)
    except Exception as exc:
        if strict:
            raise
        logger.debug("Profile lookup failed for item %s: %s", item.get("id"), exc)
        profile = get_default_profile()

    if not profile.get("target_languages"):
        fallback = getattr(settings, "target_language", "")
        profile = dict(profile)
        profile["target_languages"] = [fallback] if fallback else []
    return profile


def compute_keep_langs(profile: dict, settings) -> set[str]:
    """Return the normalised set of languages the cleanup pass must retain.

    Always includes the profile's ``target_languages``. Adds the profile's
    ``source_language`` and ``settings.source_language`` when
    ``wanted_auto_translate`` is enabled so the source-lang sidecar survives
    long enough to be translated.

    Script-variant targets (zh-hans, zh-hant) also keep their base code —
    containers/sidecars are usually tagged with the generic language
    ("chi"/"zho"/"zh" → "zh"), and those must never be trashed for a
    zh-hans profile.

    ``und``/``und1``/``und2`` placeholders are dropped: a keep-set of just
    "undetermined" would pass the non-empty guards downstream and turn the
    "empty set → no-op" safety design into "trash every recognised
    language".
    """
    from config_language_data import normalize_language_code

    keep: set[str] = set()
    codes = list(profile.get("target_languages", []))
    if getattr(settings, "wanted_auto_translate", False):
        # The profile's own source first (#254 class: keeping only the global
        # one stripped the Japanese source of a ja→ru profile).
        for src in (profile.get("source_language"), getattr(settings, "source_language", "")):
            if src:
                codes.append(src)
    for code in codes:
        if not code:
            continue
        normalised = normalize_language_code(code)
        keep.add(normalised)
        if "-" in normalised:
            keep.add(normalised.split("-", 1)[0])
    keep.difference_update({"", "und", "und1", "und2"})
    return keep
