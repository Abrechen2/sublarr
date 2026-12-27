"""Per-item processing mixin for StandaloneScanner.

Extracted from standalone/scanner.py. Owns the three big "process"
methods — ``_process_series_group``, ``_process_movie``,
``process_single_file`` — plus the inline helpers used by
``process_single_file``'s episode fallback path. All depend on
``self._get_resolver()``, ``self._get_target_languages()``,
``self._check_existing_subtitle()`` and ``self._find_common_parent()``,
which stay on :class:`StandaloneScanner` itself.

Metadata priority inside each method is: NFO file → MetadataResolver
(online) → filename.
"""

import logging
import os

logger = logging.getLogger(__name__)


def _drop_pending(unwanted: dict[str, set]) -> None:
    from services.wanted_item_scanner import _drop_pending as drop

    drop(unwanted)


def _drop_other_languages(file_paths, target_languages) -> None:
    from services.wanted_item_scanner import _drop_other_languages as drop

    drop(file_paths, target_languages)


def _embedded_streams(file_path: str):
    """ffprobe data of a video (cached), so an embedded signs track counts; None if off."""
    from config import get_settings

    if not get_settings().use_embedded_subs or not file_path.lower().endswith(
        (".mkv", ".mp4", ".m4v")
    ):
        return None
    try:
        from ass_utils import get_media_streams

        return get_media_streams(file_path, use_cache=True)
    except Exception:
        logger.debug("Standalone: ffprobe failed for %s", file_path, exc_info=True)
        return None


class _StandaloneProcessMixin:
    """Item-processing methods composed into StandaloneScanner."""

    def _wanted_kinds(self, owner: dict) -> tuple[bool, bool]:
        """(full, forced) wanted items the title's profile asks for."""
        from db.profiles import get_profile_for_item
        from services.wanted_item_scanner import _wanted_kinds

        # No fallback: an empty profile means "no [Forced]", and the title's
        # pending [Forced] rows would be dropped for a read error (the caller
        # logs it and skips the title).
        return _wanted_kinds(get_profile_for_item(owner) or {})

    def _nfo_poster(
        self,
        nfo: dict,
        title: str,
        year: int | None,
        *,
        is_anime: bool = False,
        is_movie: bool = False,
    ) -> str:
        """Poster URL for an NFO-backed title.

        Prefer the local poster found next to the NFO. NFOs that carry provider
        IDs skip the full metadata resolver, but that left ``poster_url`` empty
        when no image file sits beside the NFO (common for Jellyfin/Kodi
        libraries that keep artwork in their own database). Resolve just the
        artwork from the IDs (or title) so the Library card still has a poster.
        """
        local_poster = nfo.get("local_poster") or ""
        if local_poster:
            return local_poster
        resolver = self._get_resolver()
        if is_movie:
            poster = resolver.resolve_movie_poster(title, year=year, tmdb_id=nfo.get("tmdb_id"))
        else:
            poster = resolver.resolve_series_poster(
                title,
                year=year,
                is_anime=is_anime,
                tmdb_id=nfo.get("tmdb_id"),
                tvdb_id=nfo.get("tvdb_id"),
            )
        return poster or ""

    def _upsert_wanted_for_language(
        self,
        *,
        item_type: str,
        file_path: str,
        title: str,
        target_lang: str,
        owner: dict,
        kinds: tuple[bool, bool],
        unwanted: dict[str, set],
        season_episode: str = "",
    ) -> int:
        """The full and [Forced] wanted rows of one file and language; returns rows written.

        Standalone never created [Forced] items, so "Forced subtitles: Separate"
        did nothing in standalone mode. Kinds the profile no longer asks for
        are collected in ``unwanted`` for one ``_drop_pending`` per title.
        """
        from db.wanted import upsert_wanted_item
        from translator import detect_existing_target_for_lang

        wants_full, wants_forced = kinds
        episode = {"season_episode": season_episode} if season_episode else {}
        written = 0
        if wants_full:
            existing = self._check_existing_subtitle(file_path, target_lang)
            status = self._requeue_status(file_path, target_lang, existing, owner)
            if not (
                status == "wanted" and self._language_satisfied(file_path, target_lang, existing)
            ):
                upsert_wanted_item(
                    item_type=item_type,
                    file_path=file_path,
                    title=title,
                    existing_sub=existing or "",
                    missing_languages=[target_lang],
                    target_language=target_lang,
                    instance_name="standalone",
                    status=status,
                    **episode,
                    **owner,
                )
                from services.suspect_sidecars import note_sparse_sidecar

                note_sparse_sidecar(file_path, target_lang)
                written += 1
        else:
            unwanted["full"].add((file_path, target_lang))

        if not wants_forced:
            unwanted["forced"].add((file_path, target_lang))
        elif (
            detect_existing_target_for_lang(
                file_path, target_lang, _embedded_streams(file_path), subtitle_type="forced"
            )
            is None
        ):
            upsert_wanted_item(
                item_type=item_type,
                file_path=file_path,
                title=f"{title} [Forced]",
                existing_sub="",
                missing_languages=[target_lang],
                target_language=target_lang,
                instance_name="standalone",
                subtitle_type="forced",
                **episode,
                **owner,
            )
            written += 1
        return written

    def _process_series_group(self, title: str, files: list[dict], folder: dict) -> int:
        """Process a group of episode files belonging to one series.

        Resolves metadata once for the series, upserts standalone_series,
        then checks each episode for missing target language subtitles.

        Metadata priority: NFO file → MetadataResolver (online) → filename.

        Args:
            title: Normalized series title (lowercase).
            files: List of parsed file dicts (each with file_path key).
            folder: The watched folder dict.

        Returns:
            Number of wanted items added.
        """
        from db.standalone import upsert_standalone_series
        from standalone.nfo_parser import find_local_poster, parse_series_nfo

        # Use the first file's original title for display
        display_title = files[0].get("title", title)
        is_anime = any(f.get("is_anime", False) for f in files)
        year = None
        for f in files:
            if f.get("year"):
                year = f["year"]
                break

        # Determine series folder path (common parent)
        series_folder = self._find_common_parent([f["file_path"] for f in files])

        # --- NFO-first metadata resolution ---
        nfo = parse_series_nfo(series_folder)

        if nfo and (nfo.get("title") or nfo.get("tvdb_id") or nfo.get("tmdb_id")):
            nfo_title = nfo.get("title") or display_title
            nfo_year = nfo.get("year") or year
            nfo_is_anime = nfo.get("is_anime", is_anime)

            if nfo.get("tvdb_id") or nfo.get("tmdb_id"):
                # NFO has IDs — skip the full metadata lookup, but still fill
                # in a remote poster when no local image sits beside the NFO.
                poster_url = self._nfo_poster(nfo, nfo_title, nfo_year, is_anime=nfo_is_anime)
                meta: dict = {}
            else:
                # NFO has title but no IDs — enrich via resolver
                resolver = self._get_resolver()
                meta = resolver.resolve_series(nfo_title, year=nfo_year, is_anime=nfo_is_anime)
                poster_url = nfo.get("local_poster") or meta.get("poster_url", "")

            series_id = upsert_standalone_series(
                title=nfo_title,
                folder_path=series_folder,
                year=nfo_year,
                tmdb_id=nfo.get("tmdb_id") or meta.get("tmdb_id"),
                tvdb_id=nfo.get("tvdb_id") or meta.get("tvdb_id"),
                anilist_id=nfo.get("anilist_id") or meta.get("anilist_id"),
                imdb_id=nfo.get("imdb_id") or meta.get("imdb_id", ""),
                poster_url=poster_url,
                is_anime=nfo_is_anime,
                episode_count=len(files),
                season_count=meta.get("season_count") or 0,
                metadata_source="nfo",
            )
            resolved_title = nfo_title
        else:
            # No usable NFO — fall back to MetadataResolver
            resolver = self._get_resolver()
            meta = resolver.resolve_series(display_title, year=year, is_anime=is_anime)
            local_poster = find_local_poster(series_folder)
            poster_url = local_poster or meta.get("poster_url", "")

            series_id = upsert_standalone_series(
                title=meta.get("title", display_title),
                folder_path=series_folder,
                year=meta.get("year"),
                tmdb_id=meta.get("tmdb_id"),
                tvdb_id=meta.get("tvdb_id"),
                anilist_id=meta.get("anilist_id"),
                imdb_id=meta.get("imdb_id", ""),
                poster_url=poster_url,
                is_anime=meta.get("is_anime", is_anime),
                episode_count=len(files),
                season_count=meta.get("season_count") or 0,
                metadata_source=meta.get("metadata_source", "filename"),
            )
            resolved_title = meta.get("title", display_title)

        # A folder delete may have removed the series meanwhile: write
        # nothing more for it (its rows would outlive it).
        owner_col = "standalone_series_id"
        if not self._title_exists(owner_col, series_id):
            logger.info("Standalone series %s was deleted during its scan; skipped", series_id)
            return 0

        # Stable episode ids (services/media_ids.py) for every file of
        # the group, wanted or not.
        self._record_episode_ids(series_id, files)

        # Check each episode for missing target subtitles
        wanted_added = 0
        target_languages = self._get_target_languages({"standalone_series_id": series_id})
        kinds = self._wanted_kinds({"standalone_series_id": series_id})
        unwanted: dict[str, set] = {"full": set(), "forced": set()}

        for f in files:
            if not self._title_exists(owner_col, series_id):
                logger.info("Standalone series %s was deleted during its scan", series_id)
                break
            file_path = f["file_path"]
            season = f.get("season")
            episode = f.get("episode")

            season_episode = ""
            if season is not None and episode is not None:
                season_episode = f"S{season:02d}E{episode:02d}"
            elif episode is not None:
                season_episode = f"E{episode:02d}"

            ep_title = resolved_title
            if season_episode:
                ep_title = f"{ep_title} -- {season_episode}"
            for target_lang in target_languages:
                wanted_added += self._upsert_wanted_for_language(
                    item_type="episode",
                    file_path=file_path,
                    title=ep_title,
                    target_lang=target_lang,
                    owner={"standalone_series_id": series_id},
                    kinds=kinds,
                    unwanted=unwanted,
                    season_episode=season_episode,
                )

        _drop_pending(unwanted)
        _drop_other_languages([f["file_path"] for f in files], target_languages)
        return wanted_added

    def _process_movie(self, parsed: dict, file_path: str, folder: dict) -> int:
        """Process a single movie file.

        Resolves metadata, upserts standalone_movie, checks for missing
        target language subtitles.

        Metadata priority: NFO file → MetadataResolver (online) → filename.

        Args:
            parsed: Parsed file metadata dict.
            file_path: Absolute path to the movie file.
            folder: The watched folder dict.

        Returns:
            1 if a wanted item was added, 0 otherwise.
        """
        from db.standalone import upsert_standalone_movie
        from standalone.nfo_parser import find_local_poster, parse_movie_nfo

        title = parsed.get("title", "Unknown")
        year = parsed.get("year")
        movie_folder = os.path.dirname(file_path)

        # --- NFO-first metadata resolution ---
        nfo = parse_movie_nfo(movie_folder)

        if nfo and (nfo.get("title") or nfo.get("tmdb_id")):
            nfo_title = nfo.get("title") or title
            nfo_year = nfo.get("year") or year

            if nfo.get("tmdb_id"):
                # NFO has IDs — skip the full metadata lookup, but still fill
                # in a remote poster when no local image sits beside the NFO.
                poster_url = self._nfo_poster(nfo, nfo_title, nfo_year, is_movie=True)
                tmdb_id = nfo["tmdb_id"]
                imdb_id = nfo.get("imdb_id", "")
            else:
                # NFO has title but no IDs — enrich via resolver
                resolver = self._get_resolver()
                meta = resolver.resolve_movie(nfo_title, year=nfo_year)
                poster_url = nfo.get("local_poster") or meta.get("poster_url", "")
                tmdb_id = meta.get("tmdb_id")
                imdb_id = nfo.get("imdb_id") or meta.get("imdb_id", "")

            movie_id = upsert_standalone_movie(
                title=nfo_title,
                file_path=file_path,
                year=nfo_year,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                poster_url=poster_url,
                metadata_source="nfo",
            )
            resolved_title = nfo_title
        else:
            # No usable NFO — fall back to MetadataResolver
            resolver = self._get_resolver()
            meta = resolver.resolve_movie(title, year=year)
            local_poster = find_local_poster(movie_folder)
            poster_url = local_poster or meta.get("poster_url", "")

            movie_id = upsert_standalone_movie(
                title=meta.get("title", title),
                file_path=file_path,
                year=meta.get("year"),
                tmdb_id=meta.get("tmdb_id"),
                imdb_id=meta.get("imdb_id", ""),
                poster_url=poster_url,
                metadata_source=meta.get("metadata_source", "filename"),
            )
            resolved_title = meta.get("title", title)

        # Check for missing target subtitles
        wanted_added = 0
        target_languages = self._get_target_languages({"standalone_movie_id": movie_id})
        if not self._title_exists("standalone_movie_id", movie_id):
            # Deleted by a folder delete meanwhile: write nothing for it.
            logger.info("Standalone movie %s was deleted during its scan; skipped", movie_id)
            return 0

        kinds = self._wanted_kinds({"standalone_movie_id": movie_id})
        unwanted: dict[str, set] = {"full": set(), "forced": set()}
        for target_lang in target_languages:
            wanted_added += self._upsert_wanted_for_language(
                item_type="movie",
                file_path=file_path,
                title=resolved_title,
                target_lang=target_lang,
                owner={"standalone_movie_id": movie_id},
                kinds=kinds,
                unwanted=unwanted,
            )

        _drop_pending(unwanted)
        _drop_other_languages([file_path], target_languages)
        return wanted_added

    def process_single_file(self, file_path: str) -> dict:
        """Process a single newly detected file.

        Parses the file, resolves metadata, creates/updates standalone
        entry, and creates wanted item if subtitles are missing.

        This is the callback target for the watcher's on_new_file.

        Args:
            file_path: Absolute path to the media file.

        Returns:
            Dict with type, title, wanted (bool).
        """
        from services.standalone_library import in_media_root
        from standalone.parser import parse_media_file

        # Same rule as the full scan: a file that resolves out of media_path
        # (symlink) is not registered.
        if not in_media_root(file_path):
            logger.warning("Skipped %s: it resolves outside the media folder", file_path)
            return {"type": "skipped", "title": "", "wanted": False}

        try:
            parsed = parse_media_file(file_path)

            if parsed["type"] == "movie":
                wanted = self._process_movie(
                    parsed, file_path, {"path": os.path.dirname(file_path)}
                )
                return {
                    "type": "movie",
                    "title": parsed.get("title", "Unknown"),
                    "wanted": wanted > 0,
                }
            else:
                # For a single episode file detected by the watcher, mirror the
                # NFO-first flow used by the full-scan path (_process_series_group):
                # parse tvshow.nfo first, fall back to MetadataResolver only when
                # the NFO is missing or empty. Without this, a watcher-triggered
                # upsert was overwriting NFO-sourced TVDB/TMDB IDs with whatever
                # the resolver returned (often the filename-stub during transient
                # API failures), so the same series ended up flapping between
                # metadata_source="nfo" after a full scan and metadata_source=
                # "filename" after a single watcher event. See audit S1-2.
                from db.standalone import upsert_standalone_series
                from standalone.nfo_parser import find_local_poster, parse_series_nfo

                title = parsed.get("title", "Unknown")
                is_anime = parsed.get("is_anime", False)
                year = parsed.get("year")

                # Use the same season-folder normalization as the group path
                # (_process_series_group → _find_common_parent) so that single
                # episodes detected by the watcher don't create a duplicate
                # standalone_series entry rooted at the season subfolder.
                series_folder = self._find_common_parent([file_path])

                nfo = parse_series_nfo(series_folder)

                if nfo and (nfo.get("title") or nfo.get("tvdb_id") or nfo.get("tmdb_id")):
                    nfo_title = nfo.get("title") or title
                    nfo_year = nfo.get("year") or year
                    nfo_is_anime = nfo.get("is_anime", is_anime)

                    if nfo.get("tvdb_id") or nfo.get("tmdb_id"):
                        # NFO has IDs — skip the full metadata lookup, but still
                        # fill in a remote poster when no local image sits beside
                        # the NFO.
                        poster_url = self._nfo_poster(
                            nfo, nfo_title, nfo_year, is_anime=nfo_is_anime
                        )
                        meta: dict = {}
                    else:
                        # NFO has title but no IDs — enrich via resolver
                        resolver = self._get_resolver()
                        meta = resolver.resolve_series(
                            nfo_title, year=nfo_year, is_anime=nfo_is_anime
                        )
                        poster_url = nfo.get("local_poster") or meta.get("poster_url", "")

                    series_id = upsert_standalone_series(
                        title=nfo_title,
                        folder_path=series_folder,
                        year=nfo_year,
                        tmdb_id=nfo.get("tmdb_id") or meta.get("tmdb_id"),
                        tvdb_id=nfo.get("tvdb_id") or meta.get("tvdb_id"),
                        anilist_id=nfo.get("anilist_id") or meta.get("anilist_id"),
                        imdb_id=nfo.get("imdb_id") or meta.get("imdb_id", ""),
                        poster_url=poster_url,
                        is_anime=nfo_is_anime,
                        metadata_source="nfo",
                    )
                    resolved_title = nfo_title
                else:
                    resolver = self._get_resolver()
                    meta = resolver.resolve_series(title, year=year, is_anime=is_anime)
                    local_poster = find_local_poster(series_folder)
                    poster_url = local_poster or meta.get("poster_url", "")

                    series_id = upsert_standalone_series(
                        title=meta.get("title", title),
                        folder_path=series_folder,
                        year=meta.get("year"),
                        tmdb_id=meta.get("tmdb_id"),
                        tvdb_id=meta.get("tvdb_id"),
                        anilist_id=meta.get("anilist_id"),
                        imdb_id=meta.get("imdb_id", ""),
                        poster_url=poster_url,
                        is_anime=meta.get("is_anime", is_anime),
                        metadata_source=meta.get("metadata_source", "filename"),
                    )
                    resolved_title = meta.get("title", title)

                # Check for missing subtitles
                wanted = False
                target_languages = self._get_target_languages({"standalone_series_id": series_id})
                season = parsed.get("season")
                episode = parsed.get("episode")

                season_episode = ""
                if season is not None and episode is not None:
                    season_episode = f"S{season:02d}E{episode:02d}"
                elif episode is not None:
                    season_episode = f"E{episode:02d}"

                ep_title = resolved_title
                if season_episode:
                    ep_title = f"{ep_title} -- {season_episode}"
                owner = {"standalone_series_id": series_id}
                kinds = self._wanted_kinds(owner)
                unwanted: dict[str, set] = {"full": set(), "forced": set()}
                for target_lang in target_languages:
                    if self._upsert_wanted_for_language(
                        item_type="episode",
                        file_path=file_path,
                        title=ep_title,
                        target_lang=target_lang,
                        owner=owner,
                        kinds=kinds,
                        unwanted=unwanted,
                        season_episode=season_episode,
                    ):
                        wanted = True
                _drop_pending(unwanted)
                _drop_other_languages([file_path], target_languages)

                return {
                    "type": "episode",
                    "title": resolved_title,
                    "wanted": wanted,
                }

        except Exception as e:
            logger.error("Error processing single file %s: %s", file_path, e)
            return {"type": "unknown", "title": "", "wanted": False, "error": str(e)}
