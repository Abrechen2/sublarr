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

logger = logging.getLogger(__name__)


def _provenance(video_path: str):
    """(download rows, origin rows) Sublarr recorded for ``video_path``.

    Download rows: (language, format, subtitle_type, source). Origin rows (extractions
    and syncs of a genuine sidecar): the language.
    """
    from config_language_data import normalize_language_code as canon
    from db.models.providers import SidecarOrigin, SubtitleDownload
    from extensions import db

    # The newest row per (language, format, type) decides: a manual save after a download
    # makes the file the user's, a download after a manual save makes it Sublarr's again.
    newest: dict[tuple, str] = {}
    for lang, fmt, kind, source in (
        db.session.query(
            SubtitleDownload.language,
            SubtitleDownload.format,
            SubtitleDownload.subtitle_type,
            SubtitleDownload.source,
        )
        .filter(SubtitleDownload.file_path == video_path)
        .order_by(SubtitleDownload.id)
    ):
        newest[(canon(lang), (fmt or "").lower().lstrip("."), kind or "full")] = (
            source or "provider"
        )
    downloads = [(lang, fmt, kind, source) for (lang, fmt, kind), source in newest.items()]
    origins = {
        canon(lang)
        for (lang,) in db.session.query(SidecarOrigin.language).filter(
            SidecarOrigin.video_path == video_path
        )
    }
    return downloads, origins


def _is_sublarrs(sidecar: dict, downloads, origins) -> bool:
    """Whether Sublarr itself wrote this very file.

    Provenance is per sidecar, not per language: a download row for ``.en.srt`` says
    nothing about a ``.en.forced.srt`` or a ``.en.ass`` the user put there, and a
    subtitle saved by hand in the editor (source "manual") is the user's.
    """
    from config_language_data import normalize_language_code as canon

    lang = canon(sidecar.get("language") or "")
    fmt = (sidecar.get("format") or "").lower().lstrip(".")
    modifier = sidecar.get("modifier")
    kind = modifier or "full"
    for d_lang, d_fmt, d_kind, source in downloads:
        if d_lang == lang and d_fmt == fmt and d_kind == kind and source != "manual":
            return True
    # An extraction or a sync of a genuine sidecar is recorded by language only: it
    # covers the full sidecar, never a forced/hearing-impaired variant.
    return not modifier and lang in origins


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

        downloads, origins = _provenance(video_path)
        if not downloads and not origins:
            return 0
        stale = [
            sidecar
            for sidecar in scan_subtitle_sidecars(video_path)
            if sidecar.get("language") and _is_sublarrs(sidecar, downloads, origins)
        ]
        moved = trash_batch([sidecar["path"] for sidecar in stale])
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
