"""Sidecars Sublarr downloaded that turned out to belong to another episode.

Prod 2026-10 (Clevatess): ffsubsync measured shifts beyond the sanity
threshold on subtitles of other episodes. The sync left the file alone, the
automation row went terminal, and since a target ASS was on disk the wanted
scanner never queued the episode again — the wrong subtitle stayed for good.

``quarantine_wrong_sidecar`` handles such a sidecar when it came from an
automatic provider download (never a manual upload, an extraction or a file
the user edited):

  1. blacklists the provider + subtitle id, so no search picks it again;
  2. marks the sidecar suspect — the blacklist row carries the sidecar path
     and a reason starting with :data:`SUSPECT_REASON_PREFIX` (no schema
     change). A suspect sidecar does not count as an existing subtitle for
     the wanted scanner or the search;
  3. requeues the item (a scan of its Sonarr series / Radarr movie, or a
     plain wanted row when neither knows the file).

The file itself goes to the subtitle trash (one restorable batch), so no job
can take it for an existing subtitle any more. Until 1.17.0-rc.11 it stayed on
disk until a replacement landed, and every job that asks "is there a
subtitle?" or rewrites one had to check the flag itself; prod 1.17.0 lost
quarantined episodes through one such job after another (the repair, the wanted
scan's cleanup, the translator, the sync). Files flagged while they were still
kept are moved out by :func:`trash_quarantined_on_disk`; a file the trash
cannot take stays and is still guarded by the flag.

The flag records the SHA-256 of the file it was raised on, so only those bytes
are suspect: a replacement saved in the same second is not (an mtime grace
window kept it suspect for good), and the same wrong file saved again is
refused (:func:`is_quarantined_content`).
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from db.repositories.blacklist import SUSPECT_BLOCKED_EVERYWHERE, SUSPECT_REASON_PREFIX
from services import auto_repair
from services.sidecar_lookup import is_exact_language, is_partial, matching_sidecars
from utils.file_revision import file_sha256

logger = logging.getLogger(__name__)

__all__ = ["SUSPECT_BLOCKED_EVERYWHERE", "SUSPECT_REASON_PREFIX"]
#: Only an automatic provider download is quarantined; a user's own choice
#: (manual upload, interactive pick) or an extraction never is.
_QUARANTINE_SOURCES = frozenset({"provider"})
_SIDECAR_FORMATS = ("ass", "srt")
#: Flags written before 1.17.0 carry no digest: a sidecar written later than
#: such a flag by more than this was replaced since.
_REPLACED_GRACE = timedelta(seconds=60)
_CACHE_TTL_S = 60.0
_EPISODE_RE = re.compile(r"S\d{1,3}E\d{1,4}", re.IGNORECASE)

_cache_lock = threading.Lock()
# (time, suspect sidecar path -> flag, (provider, subtitle id) -> its sidecars,
#  entries the user blocked everywhere)
_cache: (
    tuple[float, dict[str, list[_Flag]], dict[tuple[str, str], set[str]], set[tuple[str, str]]]
    | None
) = None


def invalidate_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = None


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _file_digest(path: str) -> str | None:
    """SHA-256 of the file's bytes, or None when it cannot be read.

    Read every time, never memoised: no stat field proves the bytes are the
    same (a rewrite within one timestamp tick with the mtime set back changes
    none of them). Only flagged sidecars are hashed, a handful of small files.
    """
    try:
        return file_sha256(path)
    except OSError:
        return None


class _Flag(NamedTuple):
    at: datetime
    #: SHA-256 of the flagged file; None for a flag written before 1.17.0.
    digest: str | None
    download_input: str | None = None


def _flagged_paths(file_path: str, added_at: datetime) -> list[tuple[str, _Flag]]:
    """The sidecars one suspect entry stands for, each with its own flag.

    One provider subtitle can be wrong for several videos (S01E05's subtitle
    saved for S02E05 and S03E05), but the blacklist holds one row per
    subtitle: one line per sidecar, ``path<TAB>ISO time<TAB>sha256``. A line
    without a time was flagged at ``added_at``; one without a digest predates
    1.17.0 and is judged by mtime.
    """
    flagged = []
    for line in (file_path or "").splitlines():
        path, _, rest = line.partition("\t")
        if not path:
            continue
        stamp, _, digest = rest.partition("\t")
        try:
            at = _aware(datetime.fromisoformat(stamp)) if stamp else _aware(added_at)
        except ValueError:
            at = _aware(added_at)
        digest, _, source = digest.partition("\t")
        flagged.append((path, _Flag(at, digest or None, source or None)))
    return flagged


def record_processed_download(path: str, original: bytes) -> None:
    """Record the bytes the download finished with; keep the input only when postprocessing changed it.

    The output digest lets a later audit tell the downloaded file from a replacement
    without a clock, which a restore or a copy makes useless.
    """
    from sqlalchemy import update

    from db.models.cleanup import SubtitleHash
    from extensions import db

    before = hashlib.sha256(original).hexdigest()
    after = _file_digest(path)
    if not after:
        return
    # One pair describes one download: an unchanged one clears an older download's input.
    values = {
        "download_output_sha": after,
        "download_input_sha": before if before != after else None,
    }
    # Keep save bookkeeping isolated from the calling writer's session.
    with db.engine.begin() as conn:
        conn.execute(update(SubtitleHash).where(SubtitleHash.file_path == path).values(**values))


def _flag_line(sidecar: str, expected_sha256: str | None = None) -> str:
    from db.models.cleanup import SubtitleHash
    from extensions import db

    digest = _file_digest(sidecar)
    if not digest or (expected_sha256 is not None and digest != expected_sha256):
        raise OSError("Subtitle unavailable or changed before quarantine")
    line = f"{sidecar}\t{datetime.now(UTC).isoformat()}\t{digest}"
    source = (
        db.session.query(SubtitleHash.download_input_sha)
        .filter_by(file_path=sidecar, download_output_sha=digest)
        .scalar()
    )
    if source:
        line += "\t" + source
    return line


def _load() -> tuple[dict[str, list[_Flag]], dict[tuple[str, str], set[str]], set[tuple[str, str]]]:
    """Suspect entries, cached briefly: the scanner and the search ask per file."""
    global _cache
    now = time.monotonic()
    with _cache_lock:
        if _cache is not None and now - _cache[0] < _CACHE_TTL_S:
            return _cache[1], _cache[2], _cache[3]
    try:
        from sqlalchemy import select

        from db.models.core import BlacklistEntry
        from extensions import db

        rows = db.session.execute(
            select(
                BlacklistEntry.provider_name,
                BlacklistEntry.subtitle_id,
                BlacklistEntry.file_path,
                BlacklistEntry.added_at,
                BlacklistEntry.reason,
            ).where(BlacklistEntry.reason.like(SUSPECT_REASON_PREFIX + "%"))
        ).all()
    except Exception as exc:  # noqa: BLE001 — unknown means "nothing is suspect"
        logger.debug("suspect sidecars: lookup failed: %s", exc)
        return {}, {}, set()
    suspects: dict[str, list[_Flag]] = {}
    entries: dict[tuple[str, str], set[str]] = {}
    everywhere: set[tuple[str, str]] = set()
    for provider, subtitle_id, file_path, added_at, reason in rows:
        if not added_at:
            continue
        key = (provider, str(subtitle_id))
        if (reason or "").startswith(SUSPECT_BLOCKED_EVERYWHERE):
            everywhere.add(key)
        for path, flag in _flagged_paths(file_path, added_at):
            # Two providers' wrong files can have been saved under one name.
            suspects.setdefault(_norm(path), []).append(flag)
            entries.setdefault(key, set()).add(path)
    with _cache_lock:
        _cache = (now, suspects, entries, everywhere)
    return suspects, entries, everywhere


def _suspects() -> dict[str, list[_Flag]]:
    """Suspect sidecar path → its flags (one per blacklist entry that names it)."""
    return _load()[0]


def _video_stem_of(sidecar: str) -> str:
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(sidecar)
    base = parsed.base if parsed else os.path.splitext(os.path.basename(sidecar))[0]
    return _norm(os.path.join(os.path.dirname(sidecar), base))


def blocks_result_for(provider_name: str, subtitle_id: str, video_path: str | None) -> bool:
    """Whether the blacklist keeps this provider result from ``video_path``.

    A user's blacklist entry blocks the subtitle everywhere. A suspect entry
    only blocks it for the videos it was found not to fit: the subtitle of
    S01E05 that was saved for S02E05 is still S01E05's subtitle.
    """
    from db.blacklist import is_blacklisted

    if not is_blacklisted(provider_name, str(subtitle_id)):
        return False
    _, entries, everywhere = _load()
    key = (provider_name, str(subtitle_id))
    sidecars = entries.get(key)
    if sidecars is None or key in everywhere or not video_path:
        return True
    stem = _norm(os.path.splitext(video_path)[0])
    return any(_video_stem_of(sidecar) == stem for sidecar in sidecars)


def is_suspect_sidecar(path: str) -> bool:
    """True while ``path`` holds the very bytes one of its flags was raised on."""
    flags = _suspects().get(_norm(path))
    if not flags:
        return False
    return any(_flag_holds(path, flag) for flag in flags)


def _flag_holds(path: str, flag: _Flag) -> bool:
    if flag.digest:
        return _file_digest(path) == flag.digest
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(path), tz=UTC)
    except OSError:
        return False
    return mtime <= flag.at + _REPLACED_GRACE


def _flagged_bytes(path: str) -> tuple[str | None, bool]:
    """Return the matching digest and whether the user restored those bytes.

    Old time-only flags still keep editing and repair jobs away from the file.
    """
    flags = _suspects().get(_norm(path))
    if not flags:
        return None, False
    digest = _file_digest(path)
    matching = [flag for flag in flags if flag.digest == digest]
    if not digest or not matching:
        return None, False
    return digest, _restored_since_flagged(path, matching)


def _discounted(path: str, video_path: str) -> bool:
    """True when ``path`` must not count as the subtitle: suspect or signs/credits only."""
    digest, restored = _flagged_bytes(path)
    if digest:
        return not restored
    if not auto_repair.auto_repair_enabled():
        return False
    from subtitle_dialogue import sparse_sidecar_reason

    return sparse_sidecar_reason(path, video_path) is not None


def sparse_full_sidecar(video_path: str, language: str) -> str | None:
    """Path of a full sidecar for ``language`` that is signs/credits only, or None.

    Always None unless automatic repair is enabled (services.auto_repair).
    """
    if not auto_repair.auto_repair_enabled():
        return None
    from subtitle_dialogue import sparse_sidecar_reason

    sparse = None
    for path, parsed in matching_sidecars(video_path, language):
        if is_partial(parsed):
            continue
        if not sparse_sidecar_reason(path, video_path) or _flagged_bytes(path)[1]:
            return None  # Another spelling or format already supplies the dialogue.
        sparse = sparse or path
    return sparse


def protected_text_sidecar(video_path: str, language: str) -> bool:
    """An alternate or a restored text track can satisfy a language without an upgrade.

    Only a full, unmodified SRT is eligible for SRT-to-ASS replacement.
    An embedded SRT on its own still follows the embedded extraction policy.
    """
    from subtitle_content import has_subtitle_lines

    alternate = False
    for path, parsed in matching_sidecars(video_path, language):
        if parsed.extension not in ("srt", "vtt") or is_partial(parsed):
            continue
        if not parsed.modifiers and parsed.extension == "srt":
            return _flagged_bytes(path)[1]
        if not _discounted(path, video_path) and has_subtitle_lines(path, unreadable=True):
            alternate = True
    return alternate


def existing_ignoring_suspects(video_path: str, language: str, existing: str | None):
    """``existing`` (as from ``detect_existing_target_for_lang``) minus unusable sidecars.

    Unusable are suspect sidecars (quarantined as another episode's subtitle)
    and full sidecars that hold signs/credits only (``subtitle_dialogue``; the
    file stays until a validated replacement overwrites it). A discounted ASS
    next to a genuine SRT reads as ``"srt"``; with no genuine sidecar left the
    answer is None. Unchanged when no sidecar file is involved. ``.forced`` and
    signs sidecars never match the full-sidecar names, so they are untouched.
    """
    if existing not in _SIDECAR_FORMATS:
        return existing
    from subtitle_content import has_subtitle_lines

    found = {"ass": [], "srt": []}
    for path, parsed in matching_sidecars(video_path, language):
        if not is_partial(parsed):
            family = "ass" if parsed.extension in ("ass", "ssa") else "srt"
            found[family].append(path)
    if not found[existing]:
        # A genuine embedded ASS must not be discounted because of a suspect SRT.
        return existing
    for fmt in _SIDECAR_FORMATS:
        if any(
            not _discounted(path, video_path) and has_subtitle_lines(path, unreadable=True)
            for path in found[fmt]
        ):
            return fmt
    return None


_noted_lock = threading.Lock()
_noted: set[tuple[str, str]] = set()


def note_sparse_sidecar(video_path: str, language: str) -> None:
    """Give a video its search attempts back once its full sidecar proved sparse.

    Called by a scan after it queued the item: an episode that searched in vain
    for weeks sits in slow mode, and the sparse sidecar that hid it from the
    search is the reason it never found anything. Once per file version, so a
    nightly scan does not undo slow mode again. No series rescan here (the
    caller is a scan); :func:`requeue_videos` is for callers outside one.
    Never raises.
    """
    try:
        path = sparse_full_sidecar(video_path, language)
        if not path:
            return
        digest = _file_digest(path)
        if not digest:
            return
        key = (_norm(path), digest)
        with _noted_lock:
            if key in _noted:
                return
            if len(_noted) > 8192:
                _noted.clear()
            _noted.add(key)
        _clear_backoff(video_path, language)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.debug("suspect sidecar: sparse note for %s failed: %s", video_path, exc)


def is_quarantined_content(path: str, content: bytes) -> bool:
    """True when ``content`` is a file quarantined for the video ``path`` belongs to.

    The flagged file is in the trash, so the duplicate check finds nothing on
    disk to compare against; another provider serving the same bytes would
    otherwise save the wrong subtitle again. Matched per video, not per name:
    the same bytes quarantined as ``.ger.ass`` must not return as ``.de.ass``.
    """
    suspects = _suspects()
    if not suspects:
        return False
    stem = _video_stem_of(path)
    digest = hashlib.sha256(content).hexdigest()
    return any(
        digest in (flag.digest, flag.download_input)
        for flagged, flags in suspects.items()
        if _video_stem_of(flagged) == stem
        for flag in flags
    )


def _put_back(trashed: str, original: str) -> bool:
    """Move ``trashed`` back to ``original`` unless something is there now."""
    from utils.atomic_write import move_no_replace

    try:
        move_no_replace(trashed, original)
    except FileExistsError:
        return False
    with contextlib.suppress(OSError):
        move_no_replace(trashed + ".quality.json", original + ".quality.json")
    return True


def _trash(
    sidecars: list[str], *, expected_sha256: dict[str, str], notify: bool = True
) -> list[str]:
    """Move ``sidecars`` into one restorable trash batch; returns those quarantined.

    The batch's manifest names a file before the file is moved: a batch
    without one never shows on the trash page, so a move it does not record
    would lose the file. A file whose entry cannot be written is not moved.

    Each file is checked again after the move: what was moved is what
    was at the path then, so a replacement saved in between is never taken
    for the quarantined file. It goes straight back, or — if yet another file
    landed there — stays restorable in the batch. Never raises: a file the
    trash refuses stays where it is, still flagged.
    """
    if not sidecars:
        return []
    in_trash: list[dict] = []
    quarantined: list[str] = []
    try:
        import uuid

        from config import get_settings
        from services.sidecar_trash import (
            drop_empty_batch,
            get_batch_dir,
            trash_sidecar,
            write_manifest,
        )

        media_path = getattr(get_settings(), "media_path", "/media")
        batch_id = uuid.uuid4().hex
        batch_dir = get_batch_dir(media_path, batch_id)
        for sidecar in sidecars:
            digest = expected_sha256.get(sidecar)
            if not digest or _file_digest(sidecar) != digest:
                continue
            # A fresh batch of one folder's files: no name collides, so this is
            # where trash_sidecar puts it.
            planned = {
                "original": sidecar,
                "trashed": os.path.join(batch_dir, os.path.basename(sidecar)),
                "sha256": digest,
            }
            try:
                write_manifest(batch_dir, batch_id, [*in_trash, planned])
            except OSError as exc:
                logger.warning("suspect sidecar: no trash manifest, %s stays: %s", sidecar, exc)
                break
            trashed, error = trash_sidecar(sidecar, media_path, batch_dir)
            if error:
                logger.warning("suspect sidecar: could not trash %s: %s", sidecar, error)
                continue
            entry = {"original": sidecar, "trashed": trashed}
            in_trash.append(entry)
            if _file_digest(trashed) == digest:
                entry["sha256"] = digest
                quarantined.append(sidecar)
                continue
            logger.info("suspect sidecar: %s was replaced meanwhile, putting it back", sidecar)
            if _put_back(trashed, sidecar):
                in_trash.remove(entry)
        if in_trash:
            # Drops the entries of files not moved; a failure here leaves a
            # manifest naming a few files more than the batch holds.
            write_manifest(batch_dir, batch_id, in_trash)
            if quarantined:
                _record_quarantine(quarantined, batch_id)
        else:
            drop_empty_batch(batch_dir)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecar: could not trash %s: %s", sidecars, exc)
    if notify and quarantined:
        _notify(quarantined)
    return quarantined


def _record_quarantine(quarantined: list[str], batch_id: str) -> None:
    """One action-log row per quarantine batch (wrong episode, sparse, stale)."""
    from services.action_log import record_action
    from services.action_log_undo import subtitle_language, trash_batch_undo

    single = len(quarantined) == 1
    record_action(
        "trashed",
        file_path=quarantined[0],
        language=subtitle_language(quarantined[0]) if single else None,
        summary_key="suspect_quarantined" if single else "suspect_quarantined_n",
        params=None if single else {"count": len(quarantined)},
        details={"paths": quarantined[:50], "batch_id": batch_id},
        **trash_batch_undo(batch_id),
    )


def _notify(sidecars: list[str]) -> None:
    """Tell the media servers the subtitle is gone (they would keep offering it)."""
    try:
        from providers.download_manager import _video_for_sidecar
        from services.media_server_notify import notify_media_servers_batch

        notify_media_servers_batch([_video_for_sidecar(s) or s for s in sidecars])
    except Exception as exc:  # noqa: BLE001 — a refresh is a courtesy
        logger.debug("suspect sidecar: media server refresh failed: %s", exc)


def _restored_since_flagged(path: str, flags: list[_Flag]) -> bool:
    """The user put the file back (trash restore, rollback) after it was flagged."""
    from services.foreign_tracks.sidecars import _RESTORED, _identify, _latest_origin

    identity = _identify(path)
    if identity is None:
        return False
    origin = _latest_origin(identity[0], identity[1])
    if origin is None or origin.origin != _RESTORED:
        return False
    flagged_at = max(flag.at for flag in flags)
    return _aware(origin.recorded_at) > flagged_at


def trash_quarantined_on_disk() -> int:
    """Move quarantined sidecars still on disk to the trash; returns how many.

    Those are files flagged before quarantine moved them out (1.17.0-rc.10 and
    older) and files the trash refused then. A file the user restored after it
    was flagged is theirs to keep. One trash batch per folder, one media server
    refresh for all of them. Never raises.
    """
    try:
        by_folder: dict[str, dict[str, str]] = {}
        for path in _suspects():
            if not os.path.isfile(path):
                continue
            digest, restored = _flagged_bytes(path)
            if digest and not restored:
                by_folder.setdefault(os.path.dirname(path), {})[path] = digest
        moved = [
            sidecar
            for paths in by_folder.values()
            for sidecar in _trash(sorted(paths), notify=False, expected_sha256=paths)
        ]
        if moved:
            _notify(moved)
            logger.info("suspect sidecars: moved %d quarantined file(s) to the trash", len(moved))
        return len(moved)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecars: trashing quarantined files failed: %s", exc)
        return 0


def retire_suspect_siblings(saved_path: str, language: str) -> None:
    """Remove suspect sidecars of the same video and language once ``saved_path`` landed.

    Never raises: the new subtitle is saved; a leftover is a tidy-up problem.
    """
    try:
        if not _suspects():
            return
        from providers.download_manager import _video_for_sidecar
        from services.sidecar_trash import trash_batch
        from subtitle_filename import parse_sidecar_of

        video = _video_for_sidecar(saved_path)
        if not video:
            return
        parsed = parse_sidecar_of(saved_path, os.path.splitext(os.path.basename(video))[0])
        if not parsed or parsed.modifiers:
            return
        keep = _norm(saved_path)
        stale = {}
        for other, variant in matching_sidecars(video, language):
            if variant.modifiers or _norm(other) == keep:
                continue
            if not is_exact_language(variant.language, language):
                continue  # .zh-hant or .es-419 is a track of its own
            digest, restored = _flagged_bytes(other)
            if digest and not restored:
                stale[other] = digest
        if stale:
            for path in trash_batch(list(stale), log_action="trashed", expected_sha256=stale):
                logger.info("suspect sidecar %s retired, replaced by %s", path, saved_path)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecar: could not retire siblings of %s: %s", saved_path, exc)


def retire_sparse_siblings(saved_path: str, language: str) -> None:
    """Trash the signs/credits-only full sidecar a new full subtitle replaced.

    A sparse ``.de.ass`` is kept until a real subtitle lands; when that one is
    a ``.de.srt`` it does not overwrite the ASS, and the player would offer
    both, the 10-line file first. Restorable (sidecar trash). Only with
    automatic repair enabled. Never raises.
    """
    if not auto_repair.auto_repair_enabled():
        return
    try:
        from providers.download_manager import _video_for_sidecar
        from subtitle_dialogue import sparse_sidecar_reason
        from subtitle_filename import parse_sidecar_of

        video = _video_for_sidecar(saved_path)
        if not video:
            return
        parsed = parse_sidecar_of(saved_path, os.path.splitext(os.path.basename(video))[0])
        if parsed is None or parsed.primary_modifier is not None:
            return  # only a full subtitle replaces a full one
        if sparse_sidecar_reason(saved_path, video):
            return
        keep = _norm(saved_path)
        stale = {}
        for other, variant in matching_sidecars(video, language):
            if variant.modifiers or _norm(other) == keep:
                continue
            if not is_exact_language(variant.language, language):
                continue  # .zh-hant or .es-419 is a track of its own
            digest = _file_digest(other)
            if digest and sparse_sidecar_reason(other, video) and not _flagged_bytes(other)[1]:
                stale[other] = digest
        for path in _trash(list(stale), expected_sha256=stale):
            logger.info("sparse sidecar %s retired, replaced by %s", path, saved_path)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("sparse sidecar: could not retire siblings of %s: %s", saved_path, exc)


def dialogue_loss_against_existing(
    saved_path: str, language: str, new_content: bytes
) -> str | None:
    """Why writing ``new_content`` would lose the dialogue of a subtitle already there, or None.

    Every write path funnels through ``save_subtitle``; only the SRT->ASS upgrade
    compared before replacing, so a signs track still replaced a full ASS, a full
    SRT of a re-download and a machine translation's target (prod 2026-10/11).
    Compares with the same-language full sidecar of any format; one that is itself
    signs-only is no reason to refuse. ``language`` defaults to the one in the
    file name. Never raises: no verdict means no block (logged as a warning).
    """
    try:
        from subtitle_dialogue import dialogue_drop, sparse_sidecar_reason
        from subtitle_filename import parse_subtitle_filename

        parsed = parse_subtitle_filename(saved_path)
        if parsed is None or parsed.primary_modifier is not None:
            return None  # a forced/SDH variant is not the full subtitle
        language = language or parsed.language
        from providers.download_manager import _video_for_sidecar

        video = _video_for_sidecar(saved_path)
        existing = {saved_path}
        if video and language:
            existing.update(
                other
                for other, variant in matching_sidecars(video, language)
                if not is_partial(variant)
            )
        for path in sorted(existing):
            if not os.path.isfile(path) or (video and sparse_sidecar_reason(path, video)):
                continue
            with open(path, "rb") as fh:
                reason = dialogue_drop(fh.read(), new_content)
            if reason:
                return f"{reason} ({os.path.basename(path)})"
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("replace guard skipped for %s: %s", saved_path, exc)
    return None


def _download_vouching_for(subtitle_path: str, expected=None):
    """``(video, language, download_row)`` when an automatic download wrote this file."""
    from db.quality import is_user_modified
    from services.foreign_tracks.sidecars import _identify, _latest_download, _latest_origin

    identity = _identify(subtitle_path)
    if identity is None:
        return None
    video, language, fmt = identity
    if is_user_modified(subtitle_path):
        return None
    download = _latest_download(video, language)
    if download is None or not download.subtitle_id or not download.provider_name:
        return None
    if (download.source or "provider") not in _QUARANTINE_SOURCES:
        return None
    if download.provider_name == "translation" or os.path.islink(subtitle_path):
        return None
    if (
        expected is not None
        and (_norm(video), language, download.provider_name, str(download.subtitle_id)) != expected
    ):
        return None
    old_format = (download.format or "").lower()
    if old_format != fmt:
        # Only a fresh episode audit can vouch for a converted file.
        if expected is None or (old_format, fmt) != ("srt", "ass"):
            return None
        from pathlib import Path

        from providers.format_validator import detect_format_from_content
        from services.sidecar_lookup import matching_sidecars

        path = Path(subtitle_path)
        if (
            any(
                parsed.extension == "srt" and not parsed.modifiers
                for _, parsed in matching_sidecars(video, language, occupancy=True)
            )
            or not path.is_file()
            or path.stat().st_size > 16 * 1024 * 1024
        ):
            return None
        data = path.read_bytes()
        if detect_format_from_content(data).value != "ass" or b"Dialogue:" not in data:
            return None
    origin = _latest_origin(video, language)
    if (
        origin is not None
        and origin.origin != "resync"
        and _aware(origin.recorded_at) >= _aware(download.downloaded_at)
    ):
        return None  # extracted or restored after the download
    return video, language, download


def _blacklist_for(
    provider_name: str,
    subtitle_id: str,
    language: str,
    sidecar: str,
    video: str,
    reason: str,
    *,
    expected_sha256: str | None = None,
) -> None:
    """Add a suspect entry, or add ``sidecar`` to the suspect entry already there."""
    from sqlalchemy import select

    from db.blacklist import add_blacklist_entry
    from db.models.core import BlacklistEntry
    from extensions import db

    entry = db.session.execute(
        select(BlacklistEntry).where(
            BlacklistEntry.provider_name == provider_name,
            BlacklistEntry.subtitle_id == str(subtitle_id),
        )
    ).scalar_one_or_none()
    if entry is None:
        add_blacklist_entry(
            provider_name=provider_name,
            subtitle_id=subtitle_id,
            language=language,
            file_path=_flag_line(sidecar, expected_sha256),
            title=os.path.basename(video),
            reason=f"{SUSPECT_REASON_PREFIX}: {reason}"[:500],
        )
        return
    if not (entry.reason or "").startswith(SUSPECT_REASON_PREFIX):
        return  # the user blacklisted it already: blocked everywhere
    # Flagged again (the same wrong file restored or re-picked): the line is
    # rewritten, so the flag stands for the bytes on disk now.
    lines = [
        line
        for line in (entry.file_path or "").splitlines()
        if line and _norm(line.partition("\t")[0]) != _norm(sidecar)
    ]
    entry.file_path = "\n".join([*lines, _flag_line(sidecar, expected_sha256)])
    db.session.commit()


def quarantine_wrong_sidecar(
    subtitle_path: str,
    video_path: str,
    reason: str,
    *,
    requeue: bool = True,
    expected=None,
    expected_sha256: str | None = None,
) -> bool:
    """Blacklist, flag and requeue a downloaded sidecar that belongs elsewhere.

    Returns True when the sidecar was quarantined. Never raises — the caller
    is a sync failure path that must still book its own outcome.
    """
    try:
        digest = expected_sha256 or _file_digest(subtitle_path)
        if not digest:
            return False
        vouched = _download_vouching_for(subtitle_path, expected)
        if vouched is None:
            logger.info(
                "suspect sidecar: %s not quarantined (not an automatic download): %s",
                subtitle_path,
                reason,
            )
            return False
        video, language, download = vouched
        if _file_digest(subtitle_path) != digest:
            return False
        _blacklist_for(
            download.provider_name,
            download.subtitle_id,
            language,
            subtitle_path,
            video_path or video,
            reason,
            expected_sha256=digest,
        )
        invalidate_cache()
        trashed = bool(_trash([subtitle_path], expected_sha256={subtitle_path: digest}))
        logger.warning(
            "suspect sidecar: %s (%s/%s) does not fit %s — blacklisted, %s, wanted "
            "search requeued: %s",
            subtitle_path,
            download.provider_name,
            download.subtitle_id,
            video,
            "moved to the trash" if trashed else "kept (the trash refused it)",
            reason,
        )
        if requeue:
            _requeue(video, language)
        return True
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecar: quarantine of %s failed: %s", subtitle_path, exc)
        return False


def _is_under(path: str, root: str) -> bool:
    root = _norm(root).rstrip(os.sep)
    return bool(root) and _norm(path).startswith(root + os.sep)


#: (kind, id, instance name); the name is None for the default client.
_Owner = tuple[str, int, str | None]
#: (instance name, items) of one Sonarr or Radarr.
_Listed = list[tuple[str | None, list]]


def _arr_owner(video: str, series: _Listed, movies: _Listed) -> _Owner | None:
    """The Sonarr series / Radarr movie holding ``video``, with the instance it is in."""
    from config import map_path

    for kind, listed in (("series", series), ("movie", movies)):
        for name, items in listed:
            for item in items:
                if item.get("id") and _is_under(video, map_path(item.get("path") or "")):
                    return kind, item["id"], name
    return None


def _arr_lists() -> tuple[_Listed, _Listed]:
    """The series and movies of every configured instance, not only of the first one."""
    from config import get_radarr_instances, get_sonarr_instances
    from radarr_client import get_radarr_client
    from sonarr_client import get_sonarr_client

    def clients(instances, get_client):
        names = [i.get("name") for i in instances or []]
        # An unnamed instance can only be reached as the default client.
        for name in names if names and all(names) else [None]:
            client = get_client(name) if name else get_client()
            if client is not None:
                yield name, client

    return (
        [(n, c.get_series() or []) for n, c in clients(get_sonarr_instances(), get_sonarr_client)],
        [(n, c.get_movies() or []) for n, c in clients(get_radarr_instances(), get_radarr_client)],
    )


def _rescan(owner: _Owner) -> bool:
    from services.wanted_scanner import get_scanner

    kind, item_id, name = owner
    scanner = get_scanner()
    scan = scanner.scan_series if kind == "series" else scanner.scan_movie
    outcome = scan(item_id, name) if name else scan(item_id)
    return "error" not in outcome


def _rescan_arr(video: str) -> bool:
    """Rescan the Sonarr series / Radarr movie holding ``video``; True when one ran."""
    owner = _arr_owner(video, *_arr_lists())
    return owner is not None and _rescan(owner)


def requeue_videos(videos: list[tuple[str, str]]) -> None:
    """``_requeue`` for many (video, language) pairs: each series is rescanned once."""
    if not videos:
        return
    try:
        lists = _arr_lists()
    except Exception as exc:  # noqa: BLE001 — fall back to plain rows
        logger.warning("suspect sidecar: arr lookup failed: %s", exc)
        lists = ([], [])
    rescanned: dict[_Owner, bool] = {}
    for video, language in videos:
        owner = _arr_owner(video, *lists)
        if owner is not None:
            if owner not in rescanned:
                try:
                    rescanned[owner] = _rescan(owner)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("suspect sidecar: rescan of %s failed: %s", owner, exc)
                    rescanned[owner] = False
        if owner is None or not rescanned[owner]:
            _plain_wanted_row(video, language)
        if not _clear_backoff(video, language):
            # The rescan decides what is wanted. The wrong file is gone all the same.
            logger.info("requeue: no profile wants %s for %s, not searched", language, video)


_requeued: set[tuple[str, str]] = set()


def requeue_sparse_sidecar(video_path: str, language: str) -> bool:
    """Queue a fresh search for a video whose full sidecar is signs/credits only.

    For callers outside a library scan (the health sweep): :func:`requeue_videos`
    rescans the series and clears the backoff. Nothing is deleted; the sparse
    file stays until a validated replacement overwrites it. Once per file
    version, so a nightly sweep does not undo slow mode. True when it queued.
    Never raises.
    """
    try:
        path = sparse_full_sidecar(video_path, language)
        if not path:
            return False
        digest = _file_digest(path)
        if not digest:
            return False
        key = (_norm(path), digest)
        with _noted_lock:
            if key in _requeued:
                return False
            if len(_requeued) > 8192:
                _requeued.clear()
            _requeued.add(key)
        requeue_videos([(video_path, language)])
        return True
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecar: sparse requeue of %s failed: %s", video_path, exc)
        return False


def _requeue(video: str, language: str) -> None:
    """Get a fresh wanted search for ``video``/``language``. Never raises."""
    try:
        rescanned = _rescan_arr(video)
    except Exception as exc:  # noqa: BLE001 — fall back to a plain row
        logger.warning("suspect sidecar: arr rescan for %s failed: %s", video, exc)
        rescanned = False
    if not rescanned:
        _plain_wanted_row(video, language)
    _clear_backoff(video, language)


def _clear_backoff(video: str, language: str) -> bool:
    """Let the requeued search run now, not after the item's old backoff.

    An episode that searched in vain for weeks sits in slow mode (30 days
    between attempts); its wrong subtitle being found changes the question,
    so the attempts start over (VM 191: the requeue kept the 30-day wait).
    False when the video has no wanted row in the language. Never raises.
    """
    try:
        from db.repositories.wanted import WantedRepository
        from db.wanted import get_wanted_items_by_path

        ids = [
            item["id"]
            for item in get_wanted_items_by_path(video)
            if (item.get("target_language") or "") == language
        ]
        WantedRepository().reset_search_attempts(ids)
        return bool(ids)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning(
            "suspect sidecar: could not reset backoff of %s/%s: %s", video, language, exc
        )
        return True


def _standalone_owner(video: str) -> dict:
    """``upsert_wanted_item`` kwargs linking ``video`` to its standalone series
    (folder contains it) or movie (same file), or ``{}``.

    Without them the upsert's update branch overwrote an existing row's
    standalone ids with NULL, and the row vanished from the standalone series
    page and cleanup until the next standalone scan re-adopted it.
    """
    from db.standalone import get_standalone_movies, get_standalone_series

    for movie in get_standalone_movies() or []:
        if movie.get("id") and movie.get("file_path") and _norm(movie["file_path"]) == _norm(video):
            return {"standalone_movie_id": movie["id"], "instance_name": "standalone"}
    best: dict = {}
    best_len = -1
    for series in get_standalone_series() or []:
        folder = series.get("folder_path") or ""
        if series.get("id") and _is_under(video, folder) and len(folder) > best_len:
            best_len = len(folder)
            best = {"standalone_series_id": series["id"], "instance_name": "standalone"}
    return best


def _plain_wanted_row(video: str, language: str) -> None:
    try:
        from db.wanted import upsert_wanted_item

        name = os.path.splitext(os.path.basename(video))[0]
        episode = _EPISODE_RE.search(name)
        try:
            owner = _standalone_owner(video)
        except Exception as exc:  # noqa: BLE001 — a plain row is still better than none
            logger.warning("suspect sidecar: standalone lookup for %s failed: %s", video, exc)
            owner = {}
        # The next scan of the series/movie fills in the arr ids on this row
        # (same file, language and type); standalone owners are linked here.
        upsert_wanted_item(
            item_type="episode" if episode else "movie",
            file_path=video,
            title=name,
            season_episode=episode.group(0).upper() if episode else "",
            target_language=language,
            **owner,
        )
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("suspect sidecar: could not requeue %s/%s: %s", video, language, exc)
