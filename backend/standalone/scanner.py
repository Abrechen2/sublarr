"""Standalone directory scanner -- scans watched folders for media files.

Walks configured directories, parses filenames, resolves metadata,
creates standalone_series/standalone_movies entries, and populates
wanted_items for files missing target language subtitles.
"""

import logging
import os
import re
import threading
import time

from sqlalchemy import text

from services.scheduler.cancellation import abort_requested
from standalone.scanner_process import _StandaloneProcessMixin  # noqa: F401 — re-exported
from utils.path_presence import PathPresence

logger = logging.getLogger(__name__)

# Filename stems and suffixes that mark non-episode extras (Jellyfin/Kodi convention).
# Files matching these are excluded from subtitle discovery.
_EXTRA_STEMS = frozenset({"tvshow", "movie", "trailer", "sample"})
_EXTRA_SUFFIXES = (
    "-trailer",
    "-featurette",
    "-behindthescenes",
    "-deleted",
    "-interview",
    "-scene",
    "-short",
    "-sample",
    "-theme",
)


def _is_extra_file(path: str) -> bool:
    """Return True if *path* is a media extra (trailer, featurette, …) that should
    be excluded from subtitle discovery."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return stem in _EXTRA_STEMS or any(stem.endswith(s) for s in _EXTRA_SUFFIXES)


# ---------------------------------------------------------------------------
# Module-level scanner singleton
# ---------------------------------------------------------------------------
#
# Multiple call paths (POST /scan, POST /scan/<id>, POST /series/<id>/scan,
# scheduled `standalone_scan` job) used to instantiate a fresh
# ``StandaloneScanner()`` each time. Because the per-instance ``_scan_lock``
# only protects against re-entry on the *same* object, parallel requests
# created independent scanners with independent locks and trampled each
# other at the upsert layer. The singleton below funnels every code path
# through the same instance so the lock actually serializes scans.

_scanner_singleton: "StandaloneScanner | None" = None
_scanner_singleton_lock = threading.Lock()


def get_scanner() -> "StandaloneScanner":
    """Return the process-wide ``StandaloneScanner`` instance, creating it lazily.

    Module-level singleton intentionally — see comment above. Never
    instantiate ``StandaloneScanner`` directly outside this module.
    """
    global _scanner_singleton
    if _scanner_singleton is None:
        with _scanner_singleton_lock:
            if _scanner_singleton is None:
                _scanner_singleton = StandaloneScanner()
    return _scanner_singleton


_PROBEABLE_CONTAINERS = (".mkv", ".mp4", ".m4v")


def _probe_embedded_tracks(file_path: str) -> dict | None:
    """Cached ffprobe data when embedded tracks may count, else None."""
    from config import get_settings

    if not getattr(get_settings(), "use_embedded_subs", False):
        return None
    if not file_path.lower().endswith(_PROBEABLE_CONTAINERS):
        return None
    try:
        from ass_probe import get_media_streams

        return get_media_streams(file_path, use_cache=True)
    except Exception as e:
        logger.debug("ffprobe failed for %s: %s", file_path, e)
        return None


class StandaloneScanner(_StandaloneProcessMixin):
    """Scans watched folders for video files, resolves metadata, and populates wanted_items.

    Groups episode files by series title (one metadata lookup per unique title),
    creates standalone_series/standalone_movies entries, and checks for missing
    target language subtitles using the default language profile.

    Per-item processing (``_process_series_group`` / ``_process_movie`` /
    ``process_single_file``) lives in the sibling ``scanner_process.py``
    module as ``_StandaloneProcessMixin`` — composed via multiple
    inheritance to keep this file focused on discovery + cleanup.
    """

    def __init__(self, metadata_resolver=None):
        """Initialize the scanner.

        Args:
            metadata_resolver: Optional MetadataResolver instance.
                Created lazily from config if None.
        """
        self._resolver = metadata_resolver
        self._scan_lock = threading.Lock()
        # Guards _rescan_pending together with taking and releasing
        # _scan_lock, so a request arriving as a scan ends is never dropped.
        self._pending_lock = threading.Lock()
        self._rescan_pending = False
        self._scanning = False

    @property
    def is_scanning(self) -> bool:
        """Whether a scan is currently in progress."""
        return self._scanning

    def _get_resolver(self):
        """Get or create the MetadataResolver from config settings.

        Returns:
            MetadataResolver instance (may have limited functionality if
            API keys are not configured).
        """
        if self._resolver is None:
            try:
                from config import get_settings
                from metadata import MetadataResolver

                settings = get_settings()
                self._resolver = MetadataResolver(
                    tmdb_key=getattr(settings, "tmdb_api_key", ""),
                    tvdb_key=getattr(settings, "tvdb_api_key", ""),
                    tvdb_pin=getattr(settings, "tvdb_pin", ""),
                )
            except Exception as e:
                logger.error("Failed to create MetadataResolver: %s", e)
                # Return a minimal resolver that only does filename fallback
                from metadata import MetadataResolver

                self._resolver = MetadataResolver()
        return self._resolver

    def scan_all_folders(self) -> dict:
        """Scan all enabled watched folders for media files.

        Non-blocking: while a scan is in progress the request is noted and
        the running scan makes one more pass when it ends.

        Returns:
            Summary dict (of the last pass) with keys: folders_scanned,
            series_found, movies_found, wanted_added, duration_seconds.
            Returns {"error": "scan_already_running"} when deferred.
        """
        with self._pending_lock:
            if not self._scan_lock.acquire(blocking=False):
                # Any number of requests coalesce into that one extra pass,
                # so a folder added, moved or removed meanwhile is seen.
                self._rescan_pending = True
                logger.info("Standalone scan already running; another pass follows it")
                return {"error": "scan_already_running"}
            self._rescan_pending = False
            self._scanning = True

        released = False
        try:
            while True:
                summary = self._scan_all_once()
                with self._pending_lock:
                    again = self._rescan_pending and not abort_requested()
                    self._rescan_pending = False
                    if not again:
                        self._scanning = False
                        self._scan_lock.release()
                        released = True
                        return summary
                logger.info("Standalone scan asked for during the last pass; scanning again")
        finally:
            if not released:
                with self._pending_lock:
                    self._scanning = False
                    self._scan_lock.release()

    def _scan_all_once(self) -> dict:
        """One pass over every enabled watched folder, then the cleanups."""
        start = time.time()
        total_series = 0
        total_movies = 0
        total_wanted = 0
        folders_scanned = 0

        try:
            from db.standalone import get_watched_folders

            # Least recently scanned first. A folder is stamped when its scan
            # finishes, so a pass the scheduler stops after a long first
            # folder starts with the next one instead of the same one again
            # (path order starved every later folder on slow storage).
            folders = sorted(
                get_watched_folders(enabled_only=True),
                key=lambda f: str(f.get("last_scan_at") or ""),
            )
            if not folders:
                logger.info("No enabled watched folders configured")
                # Title cleanup is skipped without folders (a dropped mount
                # must not empty the library), but rows whose title is
                # already gone are DB-only and safe to drop.
                self._sweep_orphans()
                return {
                    "folders_scanned": 0,
                    "series_found": 0,
                    "movies_found": 0,
                    "wanted_added": 0,
                    "duration_seconds": 0,
                }

            for folder in folders:
                # One watched folder is the unit: _scan_folder walks a whole
                # tree and cannot be interrupted part-way, so a stop takes
                # effect between folders and the counts below stay truthful
                # about what was actually scanned.
                if abort_requested():
                    logger.info(
                        "Standalone scan stopping as asked after %d folder(s)", folders_scanned
                    )
                    break
                try:
                    s, m, w = self._scan_folder(folder)
                    total_series += s
                    total_movies += m
                    total_wanted += w
                    folders_scanned += 1
                except Exception as e:
                    logger.error(
                        "Error scanning folder %s: %s",
                        folder.get("path", "unknown"),
                        e,
                    )

            # Cleanup: remove stale series entries (season subfolders / missing dirs)
            self._cleanup_stale_series()
            # Cleanup: remove movies whose file no longer exists
            self._cleanup_stale_movies()
            # Cleanup: remove wanted items whose files no longer exist
            self._cleanup_stale_wanted()
            # Cleanup: remove episode ids whose files no longer exist
            self._cleanup_stale_episodes()
            # Cleanup: rows of titles deleted while this pass ran
            self._sweep_orphans()

            duration = round(time.time() - start, 1)
            summary = {
                "folders_scanned": folders_scanned,
                "series_found": total_series,
                "movies_found": total_movies,
                "wanted_added": total_wanted,
                "duration_seconds": duration,
            }

            logger.info(
                "Standalone scan complete: %d folders, %d series, %d movies, %d wanted (%.1fs)",
                folders_scanned,
                total_series,
                total_movies,
                total_wanted,
                duration,
            )
            return summary

        except Exception as e:
            logger.exception("Standalone scan failed: %s", e)
            return {"error": str(e)}

    def scan_series(self, series_id: int) -> dict:
        """Re-scan a single standalone series folder.

        Walks the series' ``folder_path`` (recursive), runs the parser, and
        re-creates wanted_items for any episodes missing target-language
        subtitles. Idempotent — uses the same upsert path as the full scan.

        Returns:
            Summary dict with keys: series_id, files_found, wanted_added, error.
        """
        try:
            from db.standalone import get_standalone_series
        except Exception as e:
            return {"error": f"db unavailable: {e}", "series_id": series_id}

        series = get_standalone_series(series_id)
        if not series:
            return {"error": "series_not_found", "series_id": series_id}

        folder_path = series.get("folder_path", "")
        if not folder_path or not os.path.isdir(folder_path):
            return {
                "error": "folder_missing",
                "series_id": series_id,
                "folder_path": folder_path,
            }

        synthetic_folder = {
            "path": folder_path,
            "label": series.get("title", ""),
            "media_type": "tv",
            "enabled": True,
        }
        try:
            s_count, m_count, w_count = self.scan_folder(synthetic_folder)
            return {
                "series_id": series_id,
                "series_found": s_count,
                "movies_found": m_count,
                "wanted_added": w_count,
            }
        except Exception as e:
            logger.error("scan_series(%d) failed: %s", series_id, e, exc_info=True)
            return {"error": str(e), "series_id": series_id}

    def _recover_session(self) -> None:
        """Roll back the shared session after a per-item processing error.

        Standalone scans share the request-scoped ``db.session``. A failure
        mid-item — e.g. a ``StaleDataError`` from a row deleted by a concurrent
        scan/cleanup, or any DB error during flush — leaves that session
        needing a rollback. Without recovering it here, the NEXT series/movie
        immediately fails with 'transaction has been rolled back due to a
        previous exception', which cascades so a single early error empties the
        whole scan (episode list stayed empty until a manual rescan).
        """
        try:
            from db import get_db

            get_db().rollback()
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Session rollback after scan error failed: %s", exc)

    def scan_folder(self, folder) -> tuple:
        """Scan a single watched folder.

        Accepts either a folder dict (from DB) or a folder-path string.
        The string form is the public path used by ``launch_folder_scan``;
        it builds a minimal synthetic dict so internal helpers always see
        the same shape.

        Args:
            folder: Either a dict from DB (``path``, ``label``, ``media_type``,
                ``id``…) or an absolute folder-path string.

        Returns:
            Tuple of (series_count, movie_count, wanted_count).
        """
        if isinstance(folder, str):
            folder = {
                "path": folder,
                "label": "",
                "media_type": "auto",
                "enabled": True,
            }
        return self._scan_folder(folder)

    def _scan_folder(self, folder: dict) -> tuple:
        """Scan a single watched folder.

        Args:
            folder: Dict from DB with path, label, media_type, etc.

        Returns:
            Tuple of (series_count, movie_count, wanted_count).
        """
        from config import get_settings
        from standalone.parser import group_files_by_series, is_video_file, parse_media_file

        folder_path = folder["path"]
        folder_id = folder.get("id")

        def _stamp() -> None:
            """Update last_scan_at if the folder is real (has an id)."""
            if not folder_id:
                return
            try:
                from db.standalone import update_watched_folder_last_scan

                update_watched_folder_last_scan(int(folder_id))
            except Exception as e:
                logger.debug("Failed to update last_scan_at for folder %s: %s", folder_id, e)

        if self._folder_removed(folder):
            logger.info("Watched folder %s was removed; not scanned", folder_path)
            return (0, 0, 0)

        if not os.path.isdir(folder_path):
            logger.warning("Watched folder does not exist: %s", folder_path)
            return (0, 0, 0)

        skip_extras = getattr(get_settings(), "standalone_skip_extras", True)

        # Collect all video files. ``followlinks=True`` is intentional —
        # homelab media trees frequently use symlinks to flatten library
        # layouts — but Python's os.walk does NOT detect cycles when
        # following links, so a kreis-symlink (``/media/x → /media/``)
        # would walk forever. We track every directory by its
        # ``(st_dev, st_ino)`` tuple and prune subdirectories we've
        # already entered. Short-circuits at first repeat so total
        # traversal stays linear.
        #
        # With a ``media_path`` set, nothing that resolves out of it is
        # registered: every use of a standalone path re-checks it against
        # ``media_path`` and would refuse it anyway. A watched folder that
        # resolves outside (added before 1.18, or turned into a symlink
        # since) is not walked at all; inside one, symlinks leading out are
        # skipped. Nothing is deleted for it: the cleanups go by existence.
        from services.standalone_library import in_media_root

        guard_media = bool(getattr(get_settings(), "media_path", ""))
        if guard_media and not in_media_root(folder_path):
            logger.warning(
                "Watched folder %s resolves outside the media folder; not scanned", folder_path
            )
            return (0, 0, 0)
        escaped: list[str] = []
        video_files = []
        seen_dirs: set[tuple[int, int]] = set()
        for root, dirs, files in os.walk(folder_path, followlinks=True):
            try:
                root_stat = os.stat(root)
            except OSError as e:
                logger.warning("Skipping unreachable directory %s: %s", root, e)
                dirs[:] = []
                continue
            root_key = (root_stat.st_dev, root_stat.st_ino)
            if root_key in seen_dirs:
                # Cycle detected — pruning prevents infinite descent.
                logger.warning(
                    "Symlink cycle detected at %s; pruning to avoid infinite walk",
                    root,
                )
                dirs[:] = []
                continue
            seen_dirs.add(root_key)

            # Filter children: drop any subdir whose inode we've already
            # visited so we never descend into a cycle (the os.walk above
            # would happily re-enter without this).
            pruned: list[str] = []
            for d in dirs:
                child = os.path.join(root, d)
                try:
                    cstat = os.stat(child)
                except OSError:
                    continue
                if (cstat.st_dev, cstat.st_ino) in seen_dirs:
                    logger.debug("Pruning already-visited subdir: %s", child)
                    continue
                if guard_media and os.path.islink(child) and not in_media_root(child):
                    escaped.append(child)
                    continue
                pruned.append(d)
            dirs[:] = pruned

            for filename in files:
                full_path = os.path.join(root, filename)
                if is_video_file(full_path) and (not skip_extras or not _is_extra_file(full_path)):
                    if guard_media and os.path.islink(full_path) and not in_media_root(full_path):
                        escaped.append(full_path)
                        continue
                    video_files.append(full_path)

        if escaped:
            logger.warning(
                "Skipped %d symlink(s) in %s that lead outside the media folder (first: %s)",
                len(escaped),
                folder_path,
                escaped[0],
            )

        if not video_files:
            logger.debug("No video files in %s", folder_path)
            _stamp()
            return (0, 0, 0)

        logger.info("Found %d video files in %s", len(video_files), folder_path)

        series_count = 0
        movie_count = 0
        wanted_count = 0

        # Group episode files by series title
        series_groups = group_files_by_series(video_files)

        # Collect movie files (not grouped into series)
        movie_files = []
        grouped_paths = set()
        for files_list in series_groups.values():
            for f in files_list:
                grouped_paths.add(f["file_path"])

        for vf in video_files:
            if vf not in grouped_paths:
                try:
                    parsed = parse_media_file(vf)
                    if parsed["type"] == "movie":
                        movie_files.append((vf, parsed))
                except Exception as e:
                    logger.warning("Failed to parse %s: %s", vf, e)

        # The folder can be deleted or moved while this runs. The route
        # removes its titles then, but this scan would bring back the ones
        # it commits afterwards: stop early and prune them once done.
        removed = False

        # Process series groups
        for title, files in series_groups.items():
            if self._folder_removed(folder):
                removed = True
                break
            try:
                w = self._process_series_group(title, files, folder)
                series_count += 1
                wanted_count += w
            except Exception as e:
                logger.error("Error processing series '%s': %s", title, e)
                self._recover_session()

        # Process movies
        for file_path, parsed in movie_files:
            if removed or self._folder_removed(folder):
                removed = True
                break
            try:
                w = self._process_movie(parsed, file_path, folder)
                movie_count += 1
                wanted_count += w
            except Exception as e:
                logger.error("Error processing movie '%s': %s", file_path, e)
                self._recover_session()

        if removed or self._folder_removed(folder):
            self._prune_removed_folder(folder_path)
            return (0, 0, 0)

        _stamp()
        return (series_count, movie_count, wanted_count)

    @staticmethod
    def _folder_removed(folder: dict) -> bool:
        """Whether the watched folder was deleted or moved since it was read.

        Only a folder from the DB (with an id) can tell; when the lookup
        fails the folder counts as still there, so nothing is pruned on a
        guess. Plain SQL, because the session's identity map would hand back
        the row as this scan first loaded it.
        """
        folder_id = folder.get("id")
        if not folder_id:
            return False
        try:
            from db import get_db

            row = (
                get_db()
                .execute(
                    text("SELECT path FROM watched_folders WHERE id=:id"), {"id": int(folder_id)}
                )
                .fetchone()
            )
        except Exception as e:
            logger.debug("Watched folder %s lookup failed: %s", folder_id, e)
            return False
        return row is None or row[0] != folder.get("path")

    @staticmethod
    def _title_exists(column: str, title_id: int) -> bool:
        """Whether the standalone series/movie row still exists.

        ``column`` is ``standalone_series_id`` or ``standalone_movie_id``.
        A folder delete can remove the title while this scan processes it;
        its rows written afterwards would outlive it. Plain SQL (see
        ``_folder_removed``). When the lookup fails the title counts as
        there; the orphan sweep is the net for that case.
        """
        table = "standalone_series" if column == "standalone_series_id" else "standalone_movies"
        try:
            from db import get_db

            row = (
                get_db()
                .execute(
                    text(f"SELECT 1 FROM {table} WHERE id=:id"), {"id": int(title_id)}
                )  # sql-identifiers-only
                .fetchone()
            )
        except Exception as e:
            logger.debug("Standalone %s %s lookup failed: %s", table, title_id, e)
            return True
        return row is not None

    def _sweep_orphans(self) -> None:
        """Delete rows whose standalone title no longer exists (DB only)."""
        try:
            from services.standalone_manager import sweep_orphan_standalone_rows

            sweep_orphan_standalone_rows()
        except Exception as e:
            logger.error("Standalone orphan sweep failed: %s", e)
            self._recover_session()

    def _prune_removed_folder(self, folder_path: str) -> None:
        """Remove the titles this scan committed for a folder removed meanwhile."""
        try:
            from db.standalone import get_watched_folders
            from services.standalone_manager import remove_titles_left_by_folder

            remaining = [f.get("path") or "" for f in get_watched_folders(enabled_only=False) or []]
            result = remove_titles_left_by_folder(folder_path, remaining)
            logger.info(
                "Watched folder %s was removed during its scan: pruned %d series, %d movies",
                folder_path,
                result.get("series_removed", 0),
                result.get("movies_removed", 0),
            )
        except Exception as e:
            logger.error("Pruning titles of removed folder %s failed: %s", folder_path, e)
            self._recover_session()

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _get_target_languages(self, owner: dict | None = None) -> list[str]:
        """Target languages of the profile of ``owner`` (default profile without one).

        ``owner`` is ``{"standalone_series_id": id}`` or
        ``{"standalone_movie_id": id}``; the title's own profile assignment
        (stored under its owner key) wins over the default profile.

        Falls back to the global target_language setting when the profile has
        no target_languages configured, with a warning so users can spot a
        misconfigured profile.

        Returns:
            List of target language codes.
        """
        try:
            from db.profiles import get_default_profile, get_profile_for_item

            profile = get_profile_for_item(owner) if owner else get_default_profile()
            if profile:
                langs = profile.get("target_languages", [])
                if langs:
                    return langs
                logger.warning(
                    "Standalone: default profile %r has no target_languages — "
                    "falling back to settings.target_language. Configure the "
                    "default profile to silence this warning.",
                    profile.get("name", "?"),
                )
        except Exception:
            if owner:
                # A title's languages also decide which pending rows it drops;
                # a guess here deleted the rows of its real languages.
                logger.warning("Standalone: cannot read the profile of %s", owner)
                raise
            logger.debug("Standalone: failed to read default profile", exc_info=True)

        # Fallback to global config
        try:
            from config import get_settings

            settings = get_settings()
            return [settings.target_language]
        except Exception:
            return ["de"]  # Ultimate fallback

    def _check_existing_subtitle(self, file_path: str, target_lang: str) -> str | None:
        """Check if a target language subtitle already exists for a file.

        Embedded tracks count when ``use_embedded_subs`` is on, the same rule
        as the Sonarr/Radarr scanner (``_check_language_for_item``). Until
        Forgejo #36 only sidecars counted here, so a file with an embedded
        target ASS was still searched at providers.

        Args:
            file_path: Path to the video file.
            target_lang: Target language code.

        Returns:
            "ass" for a sidecar ASS, "embedded_ass" for an embedded ASS, "srt"
            for a sidecar SRT, "embedded_srt" for only an embedded SRT, None if
            nothing found. Use ``_language_satisfied`` to decide on the result.
        """
        try:
            from ass_probe import has_target_language_stream
            from services.suspect_sidecars import existing_ignoring_suspects
            from translator import detect_existing_target_for_lang

            sidecar = detect_existing_target_for_lang(file_path, target_lang)
            sidecar = existing_ignoring_suspects(file_path, target_lang, sidecar)
            if sidecar == "ass":
                return "ass"
            probe_data = _probe_embedded_tracks(file_path)
            embedded = has_target_language_stream(probe_data, target_lang) if probe_data else None
            if embedded == "ass":
                return "embedded_ass"
            if sidecar:
                return sidecar
            return "embedded_srt" if embedded == "srt" else None
        except Exception as e:
            logger.debug("Could not check existing subs for %s: %s", file_path, e)
            return None

    def _requeue_status(
        self, file_path: str, target_lang: str, existing: str | None, owner: dict
    ) -> str:
        """``provisional`` when our own translation serves the language, else ``wanted``.

        Same rule as the Sonarr/Radarr scanner (``_requeue_status`` there): a
        machine translation is the last resort, so with the profile keeping the
        search open it does not satisfy the language, and its row must stay
        with ``mt_reseek`` instead of turning back into ``wanted`` — which
        would re-translate it. ``owner`` carries ``standalone_series_id`` or
        ``standalone_movie_id`` for the profile lookup.
        """
        if existing not in ("ass", "srt"):
            return "wanted"
        from db.providers import is_machine_translated
        from services.mt_provisional import resolve_keep_seeking

        if resolve_keep_seeking(owner) and is_machine_translated(file_path, target_lang, existing):
            return "provisional"
        return "wanted"

    def _record_episode_ids(self, series_id: int, files: list[dict]) -> None:
        """Give every episode file of a series group its ``standalone_episodes`` row."""
        try:
            from services.standalone_library import ensure_episode_ids

            ensure_episode_ids(
                series_id,
                [
                    (f["file_path"], {"season": f.get("season"), "episode": f.get("episode")})
                    for f in files
                    if f.get("file_path")
                ],
            )
        except Exception as e:
            logger.warning(
                "Standalone: could not record episode ids for series %s: %s", series_id, e
            )
            self._recover_session()

    def _language_satisfied(self, file_path: str, target_lang: str, existing: str | None) -> bool:
        """Whether ``existing`` means no wanted item is needed for this language.

        A row created before embedded tracks counted (Forgejo #36) would
        otherwise stay wanted and keep being searched: the cleanup pass only
        looks at sidecars. So when an EMBEDDED ASS satisfies the language, a
        leftover row is dropped here, where the file was just probed anyway.
        A provisional row is kept — it tracks a machine translation still
        seeking its original. A sidecar ASS drops nothing, for the same reason.
        """
        from config import get_settings
        from services.suspect_sidecars import protected_text_sidecar

        srt_satisfied = existing in ("srt", "embedded_srt") and (
            not get_settings().upgrade_enabled
            or (existing == "srt" and protected_text_sidecar(file_path, target_lang))
        )
        if existing == "embedded_ass" or (existing == "embedded_srt" and srt_satisfied):
            self._drop_stale_wanted(file_path, target_lang)
            return True
        return existing == "ass" or srt_satisfied

    def _drop_stale_wanted(self, file_path: str, target_lang: str) -> None:
        try:
            from db.repositories.wanted import WantedRepository
            from db.wanted import delete_wanted_item

            item = WantedRepository().get_wanted_by_file_path(
                file_path, target_language=target_lang, subtitle_type="full"
            )
            if item and item.get("status") != "provisional":
                delete_wanted_item(item["id"])
                logger.info(
                    "Standalone: embedded %s track satisfies %s — dropped wanted item %s",
                    target_lang,
                    file_path,
                    item["id"],
                )
        except Exception as e:
            logger.debug("Could not drop stale wanted item for %s: %s", file_path, e)

    # Matches typical season subfolder names: Season 1, Staffel 2, Saison 3, S01, etc.
    _SEASON_FOLDER_RE = re.compile(
        r"^(season|staffel|saison|serie|stagione|temporada|s\d+)\b",
        re.IGNORECASE,
    )

    def _find_common_parent(self, paths: list[str]) -> str:
        """Find the common parent directory of a list of file paths.

        Always returns the series root — never a season subfolder.  When all
        files live under a single season directory (e.g. Season 1/), the parent
        of that directory is returned so that subsequent scans covering more
        seasons don't create duplicate standalone_series entries.

        Args:
            paths: List of absolute file paths.

        Returns:
            The deepest common parent directory, normalized to series root.
        """
        if not paths:
            return ""
        if len(paths) == 1:
            common = os.path.dirname(paths[0])
        else:
            common = os.path.commonpath(paths)
            if os.path.isfile(common):
                common = os.path.dirname(common)

        # If the result is itself a season subfolder, go up one level so that
        # the key stored in standalone_series always points to the series root.
        basename = os.path.basename(common)
        if self._SEASON_FOLDER_RE.match(basename):
            common = os.path.dirname(common)

        return common

    @staticmethod
    def _watched_roots_reachable() -> bool:
        """Probe every enabled watched folder before destructive cleanup.

        If ANY watched folder fails ``os.stat`` we treat the entire cleanup
        pass as unsafe and abort. This catches the NFS-disconnect /
        Unraid-share-reload class of failure where ``os.path.isdir`` /
        ``os.path.exists`` would return False for files that are merely
        temporarily unreachable, leading to mass-delete of correct rows.

        Returns:
            True if every enabled watched folder responds to ``os.stat``;
            False (and logs a warning) if any one of them is unreachable
            or no watched folders are configured. Empty-folder-list also
            returns False because cleanup against an empty list would
            wipe every standalone row in the DB.
        """
        try:
            from db.standalone import get_watched_folders

            folders = get_watched_folders(enabled_only=True)
        except Exception as e:
            logger.warning(
                "Standalone cleanup probe: could not list watched folders (%s); "
                "skipping to avoid mass-delete",
                e,
            )
            return False

        if not folders:
            logger.debug(
                "Standalone cleanup probe: no enabled watched folders — "
                "skipping cleanup (would otherwise wipe every standalone row)",
            )
            return False

        for f in folders:
            path = f.get("path", "")
            if not path:
                continue
            try:
                os.stat(path)
            except OSError as e:
                logger.warning(
                    "Standalone cleanup probe: watched folder %s unreachable (%s); "
                    "aborting cleanup pass to prevent mass-delete on transient "
                    "mount issue",
                    path,
                    e,
                )
                return False
        return True

    def _cleanup_stale_series(self) -> int:
        """Remove standalone_series entries whose folder no longer exists or is
        a season subfolder (artefact of earlier scans before series-root
        normalization was enforced).

        Cascades to ``wanted_items`` so that no orphan rows reference the
        deleted series. Aborts (returns 0) when any watched root is
        unreachable — see ``_watched_roots_reachable``.

        Returns:
            Number of series rows removed.
        """
        if not self._watched_roots_reachable():
            return 0

        try:
            from db.standalone import get_standalone_series
            from services.standalone_manager import delete_series_cascade

            all_series = get_standalone_series()
            if not all_series:
                return 0

            roots = self._enabled_roots()
            presence = PathPresence()
            to_remove = []
            for s in all_series:
                folder = s.get("folder_path", "")
                basename = os.path.basename(folder)
                if self._SEASON_FOLDER_RE.match(basename):
                    to_remove.append(s["id"])
                elif os.path.join(folder, "").startswith(roots) and presence.is_gone(folder):
                    # Only below a probed root, and only when the disk vouches
                    # for it: an I/O error on a NAS is not a deleted series.
                    to_remove.append(s["id"])

            for sid in to_remove:
                # Cascade through services layer so wanted_items pointing to
                # this series get removed in the same transaction. Without
                # the cascade those rows would survive as orphans
                # (standalone_series_id → non-existent row), which the UI
                # rendered as "blank series" entries.
                delete_series_cascade(sid)

            if to_remove:
                logger.info(
                    "Standalone cleanup: removed %d stale/season-subfolder series entries",
                    len(to_remove),
                )

            return len(to_remove)

        except Exception as e:
            logger.error("Standalone series cleanup failed: %s", e)
            return 0

    @staticmethod
    def _enabled_roots() -> tuple[str, ...]:
        """Enabled watched folders, each ending in a separator.

        Cleanups only judge paths below these: a disabled folder is not
        probed by ``_watched_roots_reachable`` and may be offline.
        """
        from db.standalone import get_watched_folders

        return tuple(
            os.path.join(f["path"], "")
            for f in get_watched_folders(enabled_only=True)
            if f.get("path")
        )

    def _cleanup_stale_movies(self) -> int:
        """Remove standalone movies whose file no longer exists.

        Movies are keyed by file path, so a moved film came back as a second
        record beside the stale one. Cascades to ``wanted_items``; aborts
        (returns 0) when any watched root is unreachable.
        """
        if not self._watched_roots_reachable():
            return 0
        try:
            from db.standalone import get_standalone_movies
            from services.standalone_manager import delete_movie_cascade

            roots = self._enabled_roots()
            presence = PathPresence()
            stale = [
                m["id"]
                for m in get_standalone_movies() or []
                if (path := m.get("file_path") or "")
                and path.startswith(roots)
                and presence.is_gone(path)
            ]
            for movie_id in stale:
                delete_movie_cascade(movie_id)
            if stale:
                logger.info("Standalone cleanup: removed %d movies whose file is gone", len(stale))
            return len(stale)
        except Exception as e:
            logger.error("Standalone movie cleanup failed: %s", e)
            self._recover_session()
            return 0

    def _cleanup_stale_wanted(self) -> int:
        """Remove standalone wanted items whose files no longer exist on disk.

        Aborts (returns 0) when any watched root is unreachable — see
        ``_watched_roots_reachable``.

        Returns:
            Number of items removed.
        """
        if not self._watched_roots_reachable():
            return 0

        try:
            from config import get_settings
            from db import get_db

            skip_extras = getattr(get_settings(), "standalone_skip_extras", True)
            db = get_db()
            rows = db.execute(
                text("SELECT id, file_path FROM wanted_items WHERE instance_name='standalone'")
            ).fetchall()

            roots = self._enabled_roots()
            presence = PathPresence()
            to_remove = []
            for row in rows:
                if (
                    skip_extras
                    and _is_extra_file(row[1])
                    or row[1].startswith(roots)
                    and presence.is_gone(row[1])
                ):
                    to_remove.append(row[0])

            if to_remove:
                from db.wanted import delete_wanted_items_by_ids

                delete_wanted_items_by_ids(to_remove)
                logger.info(
                    "Standalone cleanup: removed %d stale wanted items",
                    len(to_remove),
                )

            return len(to_remove)

        except Exception as e:
            logger.error("Standalone cleanup failed: %s", e)
            return 0

    def _cleanup_stale_episodes(self) -> int:
        """Remove episode ids whose file is gone or whose series no longer exists.

        Same guard as the other cleanups: nothing is removed while a watched
        root is unreachable, so a mount hiccup cannot reassign ids.
        """
        if not self._watched_roots_reachable():
            return 0
        try:
            from db.repositories.standalone_episodes import StandaloneEpisodeRepository
            from db.standalone import get_standalone_series

            repo = StandaloneEpisodeRepository()
            series_ids = {s["id"] for s in get_standalone_series() or []}
            roots = self._enabled_roots()
            presence = PathPresence()
            stale = [
                e["id"]
                for e in repo.get_all_episodes()
                if e["standalone_series_id"] not in series_ids
                or (e["file_path"].startswith(roots) and presence.is_gone(e["file_path"]))
            ]
            removed = repo.delete_episodes_by_ids(stale)
            if removed:
                logger.info("Standalone cleanup: removed %d stale episode ids", removed)
            return removed
        except Exception as e:
            logger.error("Standalone episode cleanup failed: %s", e)
            self._recover_session()
            return 0
