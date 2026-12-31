"""Move a sidecar into the episode its release names instead of trashing it.

The wrong-episode audit finds a download whose release names another episode of
the video's own season. When that episode's video sits in the same folder and
has no subtitle in the language yet, the file is that episode's subtitle (a
season pack that counted a two-part pilot as one episode shifts every later
file by one): trashing it throws away the only correct copy.
"""

from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)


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


def move_wrong_sidecar(finding) -> str | None:
    """Move the finding's sidecar into its episode; returns the new path, None when not moved.

    The subtitle is blocked for the video it left, like a quarantine, and the
    move is recorded with an undo. Never raises: the caller falls back to the
    trash when this returns None.
    """
    from services.action_log import record_action
    from services.suspect_sidecars import _blacklist_for, _download_vouching_for, invalidate_cache

    try:
        destination = destination_for(finding)
        if destination is None:
            return None
        vouched = _download_vouching_for(finding.sidecar, finding.identity)
        if vouched is None:
            return None
        video, language, download = vouched
        reason = f"release {finding.release!r} {finding.reason}"
        # Flag the file before it moves: the flag keeps its bytes.
        _blacklist_for(
            download.provider_name,
            download.subtitle_id,
            language,
            finding.sidecar,
            finding.video,
            reason,
            expected_sha256=finding.sidecar_sha,
        )
        invalidate_cache()
        # A download in another format can arrive during the database write.
        if destination_for(finding) != destination or not move_without_overwrite(
            finding.sidecar, destination, expected_sha256=finding.sidecar_sha
        ):
            return None
        logger.warning(
            "wrong-episode audit: %s moved to %s (the release names that episode)",
            finding.sidecar,
            destination,
        )
        record_action(
            "sidecar_moved",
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
            },
            undo_kind="sidecar_move",
            undo_ref=finding.sidecar,
        )
        return destination
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("wrong-episode audit: move of %s failed: %s", finding.sidecar, exc)
        return None
