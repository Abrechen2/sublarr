"""Blacklist the download a subtitle file came from ("delete and blacklist")."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Rows that name no download a provider could offer again.
_NOT_SEARCHABLE = frozenset({"manual", "translation"})


@dataclass(frozen=True)
class SidecarOrigin:
    """The provider download behind one subtitle file."""

    provider_name: str
    subtitle_id: str
    language: str


def origin_of(subtitle_path: str) -> SidecarOrigin | None:
    """The download ``subtitle_path`` came from, or None when none can be named.

    Ask before the file moves: its video and its record are found through its name.
    A forced or HI file is a track of its own, so only a record of the same kind
    counts; the main track's download must not be blocked for it. Never raises.
    """
    try:
        return _lookup(subtitle_path)
    except Exception as exc:  # noqa: BLE001 — reported to the user as "not blacklisted"
        logger.warning("blacklist: no origin for %s: %s", subtitle_path, exc, exc_info=True)
        return None


def _lookup(subtitle_path: str) -> SidecarOrigin | None:
    from sqlalchemy import func, select

    from config_language_data import normalize_language_code
    from db.models.providers import SubtitleDownload
    from extensions import db
    from providers.download_manager import _video_for_sidecar
    from subtitle_filename import parse_sidecar_of

    video = _video_for_sidecar(subtitle_path)
    if video is None:
        return None
    parsed = parse_sidecar_of(subtitle_path, os.path.splitext(os.path.basename(video))[0])
    if parsed is None or parsed.is_backup:
        return None
    language = normalize_language_code(parsed.language) or parsed.language
    kind = parsed.primary_modifier or "full"
    rows = db.session.execute(
        select(SubtitleDownload)
        .where(SubtitleDownload.file_path.in_({video, os.path.normpath(video)}))
        .where(SubtitleDownload.language.in_({language, parsed.language}))
        .where(func.coalesce(func.nullif(SubtitleDownload.subtitle_type, ""), "full") == kind)
        .order_by(SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc())
    ).scalars()
    # The newest record of this format wrote the file. A download converted to ASS
    # keeps its SRT record.
    formats = [parsed.extension, "srt"] if parsed.extension == "ass" else [parsed.extension]
    known = list(rows)
    for fmt in formats:
        for row in known:
            if (row.format or "").lower() != fmt:
                continue
            if not row.subtitle_id or (row.provider_name or "manual") in _NOT_SEARCHABLE:
                return None
            return SidecarOrigin(row.provider_name, row.subtitle_id, row.language or language)
    return None


def blacklist_origin(origin: SidecarOrigin | None, subtitle_path: str) -> bool:
    """Block ``origin`` for searches; False when that was not possible. Never raises."""
    if origin is None:
        return False
    from db.blacklist import add_blacklist_entry

    try:
        add_blacklist_entry(
            provider_name=origin.provider_name,
            subtitle_id=origin.subtitle_id,
            language=origin.language,
            file_path=subtitle_path,
            reason="Deleted from library",
        )
        return True
    except Exception as exc:  # noqa: BLE001 — the file is in the trash already
        logger.warning("blacklist: %s not recorded: %s", subtitle_path, exc, exc_info=True)
        return False
