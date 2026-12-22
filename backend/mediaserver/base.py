"""Abstract base class for media server backends and shared data models.

All media server backends implement the same interface: health check,
item-specific refresh, and full library refresh. Adapted from the
TranslationBackend ABC pattern in translation/base.py.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from config_utils import is_under_folder as _is_under


@dataclass
class RefreshResult:
    """Result from a media server refresh call."""

    success: bool
    message: str
    server_name: str = ""
    item_id: str | None = None
    # The item was not found and ``library_fallback=False`` held the library
    # refresh back — the caller decides whether (and how often) to run one.
    needs_library_refresh: bool = False


class MediaServer(ABC):
    """Abstract base class for media server backends.

    Providers implement three required methods (health_check, refresh_item,
    refresh_library) plus get_config_fields.

    Class-level attributes for config UI and manager orchestration:
        name: Unique backend identifier (lowercase, e.g. "jellyfin", "plex", "kodi")
        display_name: Human-readable name for Settings UI
        config_fields: Declarative config field definitions for dynamic UI forms.
            Each dict: {"key": str, "label": str, "type": "text"|"password"|"number",
                        "required": bool, "default": str, "help": str}
    """

    name: str = "unknown"
    display_name: str = "Unknown"
    config_fields: list[dict] = []

    def __init__(self, **config):
        self.config = config

    @abstractmethod
    def health_check(self) -> tuple[bool, str]:
        """Check if the media server is reachable and configured correctly.

        Returns:
            (is_healthy, message) tuple
        """
        ...

    @abstractmethod
    def refresh_item(
        self, file_path: str, item_type: str = "", library_fallback: bool = True
    ) -> RefreshResult:
        """Refresh metadata for a specific item by file path.

        Args:
            file_path: Path to the media file (used to find item in server)
            item_type: "episode" or "movie" hint
            library_fallback: When the item is not found, run a full library
                refresh (default). False returns a failed result with
                ``needs_library_refresh`` set instead, so a batch caller can
                coalesce many misses into one library refresh.

        Returns:
            RefreshResult with success status
        """
        ...

    def get_library_roots(self) -> list[str]:
        """Library root folders as the media server reports them (optional)."""
        return []

    def get_library_item_folders(self, limit: int = 500) -> list[dict]:
        """Folders of up to ``limit`` series/movies as ``{"folder", "type"}``.

        ``type`` is ``"series"`` or ``"movie"``. Backends that cannot list their
        library return ``[]``; one that is unreachable raises, so the caller can
        tell "nothing there" from "could not ask".
        """
        return []

    @abstractmethod
    def refresh_library(self) -> RefreshResult:
        """Trigger a full library scan (fallback).

        Returns:
            RefreshResult with success status
        """
        ...

    def get_config_fields(self) -> list[dict]:
        """Return config field definitions for the Settings UI.

        Returns:
            List of field dicts with key, label, type, required, default, help
        """
        return self.config_fields

    def apply_path_mapping(self, file_path: str) -> str:
        """Transform file_path using optional path_mapping from config.

        path_mapping holds one or more "from_path:to_path" pairs separated by
        ";", e.g. "/media/tv:/data/tv;/media/movies:/data/films". The pair
        whose from_path is the longest prefix of file_path is applied, so a
        specific pair wins over a general one in any order. A single pair
        behaves as it always has. If no pair matches, or none is set,
        file_path is returned unchanged.

        One pair cannot describe a server that mounts each library under its
        own root, or under a name that differs in more than the prefix, and a
        path the mapping misses ends in a full library scan instead of a
        partial one.

        Args:
            file_path: Original file path

        Returns:
            Mapped file path
        """
        return self._map_path(file_path, reverse=False) or file_path

    def reverse_path_mapping(self, file_path: str) -> str | None:
        """Resolve remote playback paths only when the mapping round-trips."""
        local = self._map_path(file_path, reverse=True)
        if local and self.apply_path_mapping(local) == file_path:
            return local
        return None

    def _map_path(self, file_path: str, *, reverse: bool) -> str | None:
        path_mapping = self.config.get("path_mapping", "") or ""
        best = None
        ambiguous = False
        for pair in path_mapping.split(";"):
            pair = pair.strip()
            if ":" not in pair:
                continue
            from_path, to_path = pair.split(":", 1)
            if reverse:
                from_path, to_path = to_path, from_path
            if not _is_under(file_path, from_path):
                continue
            if best is None or len(from_path) > len(best[0]):
                best = (from_path, to_path)
                ambiguous = False
            elif reverse and best[0] == from_path and best[1] != to_path:
                ambiguous = True
        if ambiguous:
            return None

        if best is None:
            return file_path
        from_path, to_path = best
        # Join at the folder boundary whichever side spells the trailing
        # separator: "/media/tv/:/data/tv" gave "/data/tvShow/ep.mkv".
        from_root = from_path.rstrip("/\\")
        to_root = to_path.rstrip("/\\")
        return to_root + file_path[len(from_root) :]
