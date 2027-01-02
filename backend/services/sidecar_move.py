"""Move a sidecar into the episode its release names instead of trashing it.

The wrong-episode audit finds a download whose release names another episode of
the video's own season. When that episode's video sits in the same folder and
has no subtitle in the language yet, the file is that episode's subtitle (a
season pack that counted a two-part pilot as one episode shifts every later
file by one): trashing it throws away the only correct copy.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import UTC

from utils.file_revision import file_sha256
from utils.move_journal import current_owner, folder_inode, owner_is_gone, share_is_here

logger = logging.getLogger(__name__)

#: Status of a row written before its move; replaced by the outcome.
PENDING = "pending"

_EPISODE_TOKEN = re.compile(r"s\d+e\d+", re.IGNORECASE)


def _series_of(name: str) -> str:
    """What stands before the episode number of a file name, as comparable letters and digits."""
    head = _EPISODE_TOKEN.split(os.path.basename(name), maxsplit=1)[0]
    return re.sub(r"[\W_]+", "", head).lower()


def episode_video_in_folder(video: str, season: int, episode: int) -> str | None:
    """The one video of the same series beside ``video`` that holds exactly S``season``E``episode``.

    A folder can mix series; the episode number of another series proves nothing.
    """
    from services.cleanup_executors import VIDEO_EXTENSIONS
    from services.wrong_episode_audit import _video_numbering

    folder = os.path.dirname(video)
    matches = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for name in names:
        path = os.path.join(folder, name)
        if os.path.splitext(name)[1].lower() not in VIDEO_EXTENSIONS or not os.path.isfile(path):
            continue
        if _series_of(path) == _series_of(video) and _video_numbering(path) == (season, [episode]):
            matches.append(path)
    return matches[0] if len(matches) == 1 else None


def has_sidecar(video: str, language: str) -> bool:
    """Block moves into any active variant of this language, in any supported format."""
    from services.sidecar_lookup import matching_sidecars

    try:
        return bool(matching_sidecars(video, language, occupancy=True))
    except OSError as exc:
        logger.warning("Cannot check subtitle destination %s: %s", video, exc)
        return True


def has_sidecar_for_path(sidecar: str, language: str) -> bool:
    """Check the original slot again before moving a subtitle back on undo."""
    from services.sidecar_lookup import matches_language
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(sidecar)
    if not parsed or parsed.is_backup or not matches_language(parsed.language, language):
        return True
    video = os.path.join(os.path.dirname(sidecar), parsed.base + ".mkv")
    return has_sidecar(video, language)


def destination_for(finding) -> str | None:
    """The sidecar path ``finding``'s file should move to, or None when it must be trashed."""
    from services.wrong_episode_audit import _video_numbering

    if finding.named_episode is None:
        return None
    numbering = _video_numbering(finding.video)
    if numbering is None:
        return None
    target = episode_video_in_folder(finding.video, numbering[0], finding.named_episode)
    if target is None or target == finding.video or has_sidecar(target, finding.language):
        return None
    extension = os.path.splitext(finding.sidecar)[1]
    return f"{os.path.splitext(target)[0]}.{finding.language}{extension}"


def move_without_overwrite(
    source: str, destination: str, *, expected_sha256: str | None = None
) -> bool:
    """Move ``source`` to ``destination``; False, with both untouched, when ``destination`` exists.

    ``move_no_replace`` never replaces a file at the destination, also not one that
    appeared a moment ago, and where the share cannot hard-link it creates the
    destination exclusively instead of renaming over it.
    """
    from services.sidecar_trash import move_pair

    try:
        move_pair(source, destination, expected_sha256=expected_sha256)
    except FileExistsError:
        return False
    return True


# Rows whose move runs right now in this process; anything else pending is a leftover.
_running_lock = threading.Lock()
_running: set[int] = set()


class UndoNotRecordedError(Exception):
    """The activity log took no entry, so there would be no way back: nothing moved."""


def move_wrong_sidecar(finding) -> str | None:
    """Move the finding's sidecar into its episode; returns the new path, None when not moved.

    The subtitle is blocked for the video it left, like a quarantine. The action-log
    row with the undo is written first, as ``pending``, and gets its outcome after
    the move: without a row there is no way back, so nothing moves and
    ``UndoNotRecordedError`` tells the caller to leave the file where it is. After any
    other failure this returns None, and the caller falls back to the trash.
    """
    from services.suspect_sidecars import _download_vouching_for

    try:
        destination = destination_for(finding)
        if destination is None:
            return None
        vouched = _download_vouching_for(finding.sidecar, finding.identity)
        if vouched is None:
            return None
        _video, language, download = vouched
        if not _move_recorded(finding, destination, language, download):
            return None
        logger.warning(
            "wrong-episode audit: %s moved to %s (the release names that episode)",
            finding.sidecar,
            destination,
        )
        return destination
    except UndoNotRecordedError:
        raise
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("wrong-episode audit: move of %s failed: %s", finding.sidecar, exc)
        return None


def _move_recorded(finding, destination: str, language: str, download) -> bool:
    """Reserve the undo, block the download, move the file, confirm the row.

    False when nothing moved. Without the undo nothing is blocked either: a flagged
    file that stays would be trashed by the next wanted scan.
    """
    from providers.download_manager import _video_for_sidecar
    from services.action_log import record_action
    from services.foreign_tracks.sidecars import record_moved_origin
    from services.suspect_sidecars import _blacklist_for, invalidate_cache

    with _running_lock:
        # Held while the row is new, so settling can never see it without its id here.
        row_id = record_action(
            "sidecar_moved",
            status=PENDING,
            file_path=destination,
            language=language,
            params={
                "from": os.path.basename(finding.sidecar),
                "to": os.path.basename(destination),
            },
            details={
                "from": finding.sidecar,
                "to": destination,
                "release": finding.release,
                "_moved_sha256": finding.sidecar_sha,
                "_owner": current_owner(),
                "_folder": folder_inode(finding.sidecar),
            },
            undo_kind="sidecar_move",
            undo_ref=finding.sidecar,
        )
        if row_id is None:
            raise UndoNotRecordedError(finding.sidecar)
        _running.add(row_id)
    moved = False
    try:
        # Flag the file before it moves: the flag keeps its bytes.
        _blacklist_for(
            download.provider_name,
            download.subtitle_id,
            language,
            finding.sidecar,
            finding.video,
            f"release {finding.release!r} {finding.reason}",
            expected_sha256=finding.sidecar_sha,
        )
        invalidate_cache()
        target_video = _video_for_sidecar(destination)
        # A download in another format can arrive during the database writes.
        moved = (
            target_video is not None
            and record_moved_origin(target_video, language)
            and destination_for(finding) == destination
            and move_without_overwrite(
                finding.sidecar, destination, expected_sha256=finding.sidecar_sha
            )
        )
    finally:
        _settle(row_id, "success" if moved else None)
        with _running_lock:
            _running.discard(row_id)
    return moved


def _settle(row_id: int, status: str | None) -> None:
    from db.repositories.activity import ActivityLogRepository

    try:
        ActivityLogRepository().settle(row_id, status)
    except Exception as exc:  # noqa: BLE001 — stays pending, settle_pending_moves looks again
        logger.warning("sidecar move: row %d not settled yet: %s", row_id, exc)


def settle_pending_moves() -> int:
    """Give every move a dead process left pending its real outcome; returns how many.

    The file decides: at its destination the move happened, at its old place it did
    not and the row goes. Call ``recover_interrupted_moves`` first, so a half-done
    move is settled on disk. Never raises.
    """
    from db.repositories.activity import ActivityLogRepository

    settled = 0
    try:
        for row in ActivityLogRepository().pending("sidecar_moved"):
            outcome = _outcome_of(row)
            if outcome is not None:
                _settle(row.id, outcome if outcome != _NOT_MOVED else None)
                settled += 1
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("sidecar move: pending moves not settled: %s", exc)
    return settled


# Longer than the grace period for a process on another host: a recreated container
# has a new hostname, so at its start nobody can tell yet that the old one is gone.
_SETTLE_ROUNDS = 12
_SETTLE_EVERY_S = 60


def settle_leftovers() -> None:
    """Finish or take back what a dead process left half done. Never raises."""
    from utils.atomic_write import recover_interrupted_moves

    recover_interrupted_moves()
    settle_pending_moves()


def settle_leftovers_after_start(app) -> None:
    """Settle leftovers now, and again until every older process counts as gone."""

    def again() -> None:
        for _ in range(_SETTLE_ROUNDS):
            time.sleep(_SETTLE_EVERY_S)
            try:
                with app.app_context():
                    settle_leftovers()
            except Exception:  # the next round looks again
                logger.exception("Recovery of interrupted file moves failed")

    with app.app_context():
        settle_leftovers()
    threading.Thread(target=again, name="settle-leftovers", daemon=True).start()


_NOT_MOVED = "not_moved"


def _outcome_of(row) -> str | None:
    """What became of a pending row; None while nobody can tell."""
    with _running_lock:
        if row.id in _running:
            return None
    details = json.loads(row.details_json or "{}")
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
    owner = details.get("_owner")
    if owner != current_owner() and not owner_is_gone(owner, created.timestamp()):
        return None
    source, destination = row.undo_ref or "", row.file_path or ""
    digest = details.get("_moved_sha256")
    if holds(destination, digest):
        return "success"
    if holds(source, digest):
        return _NOT_MOVED
    # Another file under one of the names proves nothing: it can lie in the bare mount point.
    if share_is_here(source, details.get("_folder"), created.timestamp()):
        return "warning"
    return None  # the share is not mounted right now


def holds(path: str, digest: str | None) -> bool:
    """Whether ``path`` is a regular file with exactly these contents."""
    try:
        return bool(digest) and file_sha256(path) == digest
    except OSError:
        return False
