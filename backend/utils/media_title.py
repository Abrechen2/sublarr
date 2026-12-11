"""Readable labels for a media path, for lists that must not show full paths."""

import os
import re

# Folder names that sit between a show folder and its files.
_SEASON_DIR = re.compile(r"^(season|staffel|series|s)\s*\d+$|^specials?$", re.IGNORECASE)


def title_from_path(path: str) -> str:
    """Best-effort show or movie title: the folder holding the file.

    A season folder ("Season 01", "Staffel 2", "Specials") is skipped so the
    show folder is used. Returns "" when the path has no folder.
    """
    folder = os.path.dirname(path or "")
    name = os.path.basename(folder)
    if name and _SEASON_DIR.match(name):
        name = os.path.basename(os.path.dirname(folder))
    return name


def file_name_of(path: str) -> str:
    """The file name alone."""
    return os.path.basename(path or "")
