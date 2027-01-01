"""Put aside the subtitles Sublarr wrote for a video that has just been replaced.

Sonarr and Radarr delete the sidecars they track together with the old video, and
only those. Whatever else sits next to the new file under the same name was
written (or synced) for another release: its timing and sometimes its content no
longer fit. Observed 2026-12-04 on Horimiya after a WEB-DL was replaced by a
Crunchyroll release.

A sidecar counts as Sublarr's own when the database has a download row or an
origin row for that video and language and its recorded output digest matches.
For older records without a digest, check the write time instead. A subtitle
the user restored after the download is left alone even with the same timestamp.
Anything without a record is left alone as well. The files go to
the restorable subtitle trash and the languages are searched again; an embedded
track of the new video counts as present on that search.

Called from the Sonarr and Radarr webhooks on an upgrade, behind
``upgrade_quarantine_sidecars`` (off by default).
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# Rows of our own translations (services.mt_provisional.record_mt_output).
_TRANSLATION_SOURCES = frozenset({"machine_translation"})


def _mtime(path: str) -> datetime | None:
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), tz=UTC)
    except OSError:
        return None


def _written_with(mtime: datetime | None, recorded_at: datetime | None) -> bool:
    """Whether a file of that age is the one the record describes.

    Every writer records right after it wrote the file. A file written later was
    replaced by someone else; one that is much older was put there with its own date.
    The same window the real-sidecar check uses.
    """
    from services.foreign_tracks.sidecars import _RECORD_WRITE_WINDOW, _REWRITE_GRACE, _aware

    recorded_at = _aware(recorded_at)
    if mtime is None or recorded_at is None:
        return False
    return recorded_at - _RECORD_WRITE_WINDOW <= mtime <= recorded_at + _REWRITE_GRACE


def _provenance(video_path: str):
    """(download rows, origin rows) Sublarr recorded for ``video_path``.

    Download rows: (language, format, subtitle_type, source, downloaded_at). Origin
    rows: keep the latest origin per language so a restore supersedes an old download.
    """
    from config_language_data import normalize_language_code as canon
    from db.models.providers import SidecarOrigin, SubtitleDownload
    from extensions import db

    # The newest row per (language, format, type) decides: a manual save after a download
    # makes the file the user's, a download after a manual save makes it Sublarr's again.
    newest: dict[tuple, tuple] = {}
    for lang, fmt, kind, source, at in (
        db.session.query(
            SubtitleDownload.language,
            SubtitleDownload.format,
            SubtitleDownload.subtitle_type,
            SubtitleDownload.source,
            SubtitleDownload.downloaded_at,
        )
        .filter(SubtitleDownload.file_path == video_path)
        .order_by(SubtitleDownload.id)
    ):
        newest[(canon(lang), (fmt or "").lower().lstrip("."), kind or "full")] = (
            source or "provider",
            at,
        )
    downloads = [
        (lang, fmt, kind, source, at) for (lang, fmt, kind), (source, at) in newest.items()
    ]
    origins = {}
    for lang, origin, at in (
        db.session.query(SidecarOrigin.language, SidecarOrigin.origin, SidecarOrigin.recorded_at)
        .filter(SidecarOrigin.video_path == video_path)
        .order_by(SidecarOrigin.recorded_at, SidecarOrigin.id)
    ):
        origins[canon(lang)] = (origin, at)
    return downloads, origins


def _is_sublarrs(sidecar: dict, downloads, origins, digest: str) -> bool:
    """Whether Sublarr itself wrote this very file.

    Provenance is per sidecar, not per language: a download row for ``.en.srt`` says
    nothing about a ``.en.forced.srt`` or a ``.en.ass`` the user put there, and a
    subtitle saved by hand in the editor (source "manual") is the user's.
    """
    from config_language_data import normalize_language_code as canon
    from db.models.cleanup import SubtitleHash
    from extensions import db
    from services.foreign_tracks.sidecars import _aware

    lang = canon(sidecar.get("language") or "")
    fmt = (sidecar.get("format") or "").lower().lstrip(".")
    modifier = sidecar.get("modifier")
    kind = modifier or "full"
    path = sidecar["path"]
    origin, origin_at = origins.get(lang, (None, None))
    for d_lang, d_fmt, d_kind, source, at in downloads:
        if (d_lang, d_fmt, d_kind) != (lang, fmt, kind):
            continue
        if source == "manual" or (origin == "restored" and _aware(origin_at) >= _aware(at)):
            return False
        recorded = (
            db.session.query(SubtitleHash.download_output_sha).filter_by(file_path=path).scalar()
        )
        if recorded == digest:
            return True
        if recorded and source not in _TRANSLATION_SOURCES:
            # Other bytes than the download. Only a later sync of ours explains
            # them; anything else was written by somebody else.
            return (
                not modifier
                and origin == "resync"
                and _aware(origin_at) >= _aware(at)
                and _written_with(_mtime(path), origin_at)
            )
        # A translation replaces a download without recording a digest.
        return _written_with(_mtime(path), at)
    # An extraction or sync is recorded by language only and covers full tracks.
    return (
        not modifier
        and origin in {"extraction", "resync", "sweep"}
        and _written_with(_mtime(path), origin_at)
    )


def quarantine_for_upgrade(video_path: str) -> int:
    """Trash the sidecars Sublarr wrote for ``video_path`` and search again.

    Returns how many files were moved. Never raises: a failed bookkeeping step
    must not stop the pipeline that follows the webhook.
    """
    try:
        from config_language_data import normalize_language_code as canonical_language
        from services.sidecar_scan import scan_subtitle_sidecars
        from services.sidecar_trash import trash_batch
        from services.suspect_sidecars import requeue_videos
        from utils.file_revision import file_sha256

        downloads, origins = _provenance(video_path)
        if not downloads and not origins:
            return 0

        stale = []
        expected = {}
        for sidecar in scan_subtitle_sidecars(video_path):
            if not sidecar.get("language"):
                continue
            path = sidecar["path"]
            try:
                digest = file_sha256(path)
            except OSError as exc:
                logger.warning("upgrade: leaving %s in place: %s", path, exc)
                continue
            if _is_sublarrs(sidecar, downloads, origins, digest):
                stale.append(sidecar)
                expected[path] = digest
        moved = trash_batch(
            list(expected),
            expected_sha256=expected,
            log_action="trashed",
            summary_key="upgrade_quarantined",
        )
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
