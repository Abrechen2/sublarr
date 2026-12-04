"""Put aside the subtitles Sublarr wrote for a video that has just been replaced.

Sonarr and Radarr delete the sidecars they track together with the old video, and
only those. Whatever else sits next to the new file under the same name was
written (or synced) for another release: its timing and sometimes its content no
longer fit. Observed 2026-12-04 on Horimiya after a WEB-DL was replaced by a
Crunchyroll release.

A sidecar counts as Sublarr's own when the database has a download row or an
origin row for that video and language. Anything without one is left alone: the
user's own file, or one Sonarr's extra-file import brought along. The files go to
the restorable subtitle trash and the languages are searched again; an embedded
track of the new video counts as present on that search.

Called from the Sonarr and Radarr webhooks on an upgrade, behind
``upgrade_quarantine_sidecars`` (off by default).
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def _languages_with_provenance(video_path: str) -> set[str]:
    from db.models.providers import SidecarOrigin, SubtitleDownload
    from extensions import db

    languages = {
        lang
        for (lang,) in db.session.query(SubtitleDownload.language).filter(
            SubtitleDownload.file_path == video_path
        )
    }
    languages.update(
        lang
        for (lang,) in db.session.query(SidecarOrigin.language).filter(
            SidecarOrigin.video_path == video_path
        )
    )
    return languages


def _trash_batch(paths: list[str]) -> list[str]:
    """Move ``paths`` into one restorable trash batch; returns those moved.

    The manifest names a file before it is moved (a batch without one never shows
    on the trash page). A file the trash refuses stays where it is.
    """
    import uuid

    from config import get_settings
    from services.sidecar_trash import get_batch_dir, trash_sidecar, write_manifest

    media_path = getattr(get_settings(), "media_path", "/media")
    batch_id = uuid.uuid4().hex
    batch_dir = get_batch_dir(media_path, batch_id)
    entries: list[dict] = []
    moved: list[str] = []
    for path in paths:
        planned = {"original": path, "trashed": os.path.join(batch_dir, os.path.basename(path))}
        try:
            write_manifest(batch_dir, batch_id, [*entries, planned])
        except OSError as exc:
            logger.warning("upgrade: no trash manifest, %s stays: %s", path, exc)
            break
        trashed, error = trash_sidecar(path, media_path, batch_dir)
        if error:
            logger.warning("upgrade: could not trash %s: %s", path, error)
            continue
        entries.append({"original": path, "trashed": trashed})
        moved.append(path)
    if entries:
        write_manifest(batch_dir, batch_id, entries)
    return moved


def quarantine_for_upgrade(video_path: str) -> int:
    """Trash the sidecars Sublarr wrote for ``video_path`` and search again.

    Returns how many files were moved. Never raises: a failed bookkeeping step
    must not stop the pipeline that follows the webhook.
    """
    try:
        from config_language_data import normalize_language_code as canonical_language
        from services.sidecar_scan import scan_subtitle_sidecars
        from services.suspect_sidecars import requeue_videos

        written = _languages_with_provenance(video_path)
        if not written:
            return 0
        owned = {canonical_language(lang) for lang in written}
        stale = [
            sidecar
            for sidecar in scan_subtitle_sidecars(video_path)
            if sidecar.get("language") and canonical_language(sidecar["language"]) in owned
        ]
        moved = _trash_batch([sidecar["path"] for sidecar in stale])
        if moved:
            moved_set = set(moved)
            languages = {canonical_language(s["language"]) for s in stale if s["path"] in moved_set}
            requeue_videos(sorted((video_path, lang) for lang in languages))
            logger.info(
                "upgrade: %d sidecar(s) of %s put aside, %d language(s) searched again",
                len(moved),
                video_path,
                len(languages),
            )
        return len(moved)
    except Exception as exc:  # noqa: BLE001 — see docstring
        logger.warning("upgrade sidecar quarantine failed for %s: %s", video_path, exc)
        return 0
