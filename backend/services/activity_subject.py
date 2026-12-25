"""Who a file belongs to, for lists that name the show instead of the file.

The Activity lists know a job or queue row only by its video path. The Wanted
table knows the show title and the "S01E15" label; where it does not (the item
is gone, the file was never wanted), the folder and file name still carry both.
No routes imports.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from utils.media_title import title_from_path

_EPISODE = re.compile(r"\bS(\d{1,3})E(\d{1,4})\b", re.IGNORECASE)
_YEAR = re.compile(r"\((\d{4})\)")


def _season_episode(file_name: str) -> str:
    match = _EPISODE.search(file_name)
    return f"S{int(match[1]):02d}E{int(match[2]):02d}" if match else ""


def _year(path: str) -> int | None:
    """The release year the library folder carries, "Show (2025)"."""
    folder = title_from_path(path)
    match = _YEAR.search(folder) or _YEAR.search(os.path.basename(path))
    return int(match[1]) if match else None


def _from_path(path: str) -> dict:
    return {
        "series_title": title_from_path(path),
        "season_episode": _season_episode(os.path.basename(path)),
        "kind": "episode" if _season_episode(os.path.basename(path)) else "movie",
        "year": _year(path),
    }


def subjects_for(paths: Iterable[str]) -> dict[str, dict]:
    """``{path: {series_title, season_episode, kind, year}}`` for every path given."""
    from db.models.core import WantedItem
    from extensions import db

    wanted = sorted({p for p in paths if p})
    known = {}
    if wanted:
        rows = (
            db.session.query(
                WantedItem.file_path,
                WantedItem.title,
                WantedItem.season_episode,
                WantedItem.item_type,
            )
            .filter(WantedItem.file_path.in_(wanted))
            .all()
        )
        known = {row.file_path: row for row in rows}

    result: dict[str, dict] = {}
    for path in wanted:
        subject = _from_path(path)
        row = known.get(path)
        if row is not None and row.title:
            subject.update(
                series_title=row.title,
                season_episode=row.season_episode or "",
                kind="movie" if row.item_type == "movie" else "episode",
            )
        result[path] = subject
    return result
