"""AnimeTosho subtitle provider — extracts subtitles from anime releases.

AnimeTosho automatically mirrors anime torrents and extracts embedded
subtitles. Great source for high-quality fansub ASS files.

Architecture adapted from Bazarr's subliminal_patch animetosho provider (GPL-3.0).
API: https://feed.animetosho.xyz/ — the successor index. animetosho.org stopped
ingesting releases in May 2026; its attachment URLs still resolve, so the old
derivation is kept as a fallback for sidecars downloaded before the move.
"""

import logging
import os
from typing import ClassVar
from urllib.parse import urlparse

from archive_utils import extract_subtitles_from_zip
from config_language_data import normalize_language_code
from providers import _stream_download, register_provider
from providers.animetosho_matching import match_entry, match_release
from providers.animetosho_parsers import (  # noqa: F401 — re-exported for back-compat
    _ISO639_2_TO_1,
    _MAX_DECOMPRESSED_SIZE,
    _decompress_xz,
    _detect_language,
    _extract_episode_number,
)
from providers.base import (
    ProviderAuthError,
    ProviderError,
    ProviderNotApplicableError,
    ProviderRateLimitError,
    SubtitleFormat,
    SubtitleProvider,
    SubtitleResult,
    VideoQuery,
)
from providers.http_session import create_session
from security_utils import validate_download_url

logger = logging.getLogger(__name__)

FEED_API = "https://feed.animetosho.xyz/json"
# Torrent-detail requests per feed request (each costs a call).
MAX_DETAIL_CALLS = 8
ATTACH_BASE = "https://animetosho.org/storage/attach"

_SUBTITLE_EXTENSIONS = {".ass", ".srt", ".ssa"}
# Attachment language tags that name no language: the filename guess decides.
_UNTAGGED = frozenset({"", "und", "mul", "zxx", "mis"})
_FORMAT_MAP = {
    ".ass": SubtitleFormat.ASS,
    ".ssa": SubtitleFormat.SSA,
    ".srt": SubtitleFormat.SRT,
}


def _attachment_url(attach_id: int) -> str:
    """The XZ-compressed attachment lives under its own id in hex."""
    return f"{ATTACH_BASE}/{attach_id:08x}/{attach_id}.xz"


def _storage_url(url: str | None) -> str | None:
    """``url`` if it points into attachment storage, else None.

    The .xyz feed hands out ``https://animetosho.net/<file name>`` for some
    attachments — a page that does not exist, so the download 404s after the
    search already ranked the candidate (prod 2026-10-01..08: 11 times).
    Real locations live under ``/attachments/`` (.xyz, .net) or ``/storage/``
    (.org).
    """
    if not url:
        return None
    path = urlparse(url).path
    return url if path.startswith(("/attachments/", "/storage/")) else None


@register_provider
class AnimeToshoProvider(SubtitleProvider):
    """AnimeTosho subtitle provider."""

    name = "animetosho"

    # AnimeTosho has no published limit, but each search triggers 2 API calls
    # (search feed + torrent detail per entry) so we keep the per-second bound low.
    # 10000/day is a conservative self-imposed ceiling — well above typical usage.
    rate_limits: ClassVar[dict[str, dict[str, int]]] = {
        "free": {"second": 3, "hour": 500, "day": 10000},
    }
    languages = {
        "en",
        "ja",
        "de",
        "fr",
        "es",
        "it",
        "pt",
        "ru",
        "zh",
        "ko",
        "ar",
        "nl",
        "pl",
        "sv",
        "cs",
        "hu",
        "tr",
    }

    # Plugin system attributes
    config_fields = [  # no auth needed
        {
            "key": "animetosho_root_attachments",
            "label": "Torrent-level attachments",
            "type": "select",
            "options": ["off", "on"],
            "default": "on",
            "help": (
                "Also use subtitles attached to a whole torrent rather than to one "
                "of its files, when the torrent title names the episode."
            ),
        },
    ]
    rate_limit = (50, 30)
    timeout = 20
    max_retries = 2

    def __init__(self, root_attachments: str = "on", **kwargs):
        super().__init__(**kwargs)
        self.root_attachments = str(root_attachments).lower() == "on"
        self.session = None

    def initialize(self):
        logger.debug("AnimeTosho: initializing (no API key required)")
        self.session = create_session(
            max_retries=2,
            backoff_factor=1.0,
            timeout=20,
            user_agent="Sublarr/1.0",
        )
        logger.debug("AnimeTosho: session created successfully")

    def terminate(self):
        if self.session:
            self.session.close()
            self.session = None

    def health_check(self) -> tuple[bool, str]:
        if not self.session:
            return False, "Not initialized"
        try:
            resp = self.session.get(FEED_API, params={"q": "test", "num": 1})
            if resp.status_code == 200:
                return True, "OK"
            return False, f"HTTP {resp.status_code}"
        except Exception as e:
            return False, str(e)

    def _search_feed(self, params: dict, query: VideoQuery) -> list[SubtitleResult]:
        """One feed request: the subtitles of its entries that fit ``query``."""
        logger.debug("AnimeTosho: API request params: %s", params)
        resp = self.session.get(FEED_API, params=params)
        logger.debug("AnimeTosho: API response status: %d", resp.status_code)

        if resp.status_code != 200:
            logger.warning(
                "AnimeTosho search failed: HTTP %d, response: %s",
                resp.status_code,
                resp.text[:200],
            )
            return []

        entries = resp.json()
        if not isinstance(entries, list):
            logger.warning("AnimeTosho: API returned non-list response: %s", type(entries))
            return []

        logger.debug("AnimeTosho: API returned %d entries", len(entries))

        # Pre-filter: only fetch torrent details for episode-matching entries
        # to cap secondary API calls.  Batch releases (e.g. "01~12") are
        # included when the query episode falls in their range.
        results: list[SubtitleResult] = []
        detail_count = 0
        for entry in entries:
            if detail_count >= MAX_DETAIL_CALLS:
                break
            if match_entry(entry, query) is None:
                logger.debug("AnimeTosho: rejected unrelated release: %s", entry.get("title"))
                continue
            detail_count += 1
            results.extend(self._process_entry(entry, query))
        return results

    def search(self, query: VideoQuery) -> list[SubtitleResult]:
        if not self.session:
            logger.warning("AnimeTosho: cannot search - session is None")
            return []

        logger.debug(
            "AnimeTosho: searching for %s (languages: %s)", query.display_name, query.languages
        )
        results = []

        # Build search query. The name is checked before the episode number is
        # appended: without it the term would be a bare " 03", which is not a
        # search anyone wants answered — AnimeTosho would return whatever
        # matches a loose number across its whole index.
        name = (query.series_title or query.title or "").strip() if query.is_episode else ""
        if query.is_movie:
            name = (query.title or "").strip()

        if not name:
            # Not an empty result — no request is made. Returning [] here made
            # 3593 no-ops on one production instance look like 0 ms searches,
            # which is what pulled this provider's timeout below its own median
            # response time. See ProviderNotApplicableError.
            raise ProviderNotApplicableError(
                "no search term: the query carries neither a series title nor a title"
            )

        search_term = name
        if query.is_episode:
            # Prefer AniDB absolute episode when available (more precise for anime)
            if query.absolute_episode is not None:
                search_term += f" {query.absolute_episode:02d}"
            elif query.episode is not None:
                # AnimeTosho works best with episode number in search
                search_term += f" {query.episode:02d}"

        # Search AnimeTosho feed API
        try:
            params = {
                "q": search_term,
                "num": 30,  # Max results
                "aids": 0,  # Use 0 for server caching
            }

            # eid is an AniDB database id, NOT an absolute episode number.
            # Only constrain the feed when we have the actual episode identity.
            if query.anidb_id and query.anidb_episode_id:
                params["aid"] = query.anidb_id
                params["eid"] = query.anidb_episode_id
                logger.debug(
                    "AnimeTosho: using AniDB aid=%d eid=%d",
                    query.anidb_id,
                    query.anidb_episode_id,
                )

            results = self._search_feed(params, query)
            if not results and "eid" not in params and query.is_episode and query.season:
                # Without the AniDB episode the feed is a text search ranked by
                # date: "Show 05" fills with the airing season's episode 5 and
                # its batch, so season 1's BD packs never reach the page (prod
                # 2026-11: Mushoku Tensei S01E02-E15 while S03 aired E01-E15).
                # The season named instead finds the packs.
                results = self._search_feed(dict(params, q=f"{name} S{query.season}"), query)

        except (ProviderRateLimitError, ProviderAuthError):
            # Re-raise: the coordinator's rate-limit handler + Phase 3 learning
            # need to see these. Swallowing them here hides the 429 from the
            # budget manager and keeps us hammering the endpoint.
            raise
        except Exception as e:
            logger.error("AnimeTosho search error: %s", e, exc_info=True)

        logger.info("AnimeTosho: found %d subtitle results", len(results))
        if results:
            logger.debug(
                "AnimeTosho: top result - %s (score: %d, format: %s, language: %s)",
                results[0].filename,
                results[0].score,
                results[0].format.value,
                results[0].language,
            )
        return results

    def _fetch_torrent_detail(self, entry_id: int) -> dict | None:
        """Fetch full torrent detail including file/attachment listing.

        AnimeTosho's search feed does not include file listings.  A second
        request to ``?show=torrent&id=<entry_id>`` returns the complete
        torrent object with a ``files`` array, where each file has an
        ``attachments`` list of extracted subtitle/font tracks.
        """
        try:
            resp = self.session.get(FEED_API, params={"show": "torrent", "id": entry_id})
            if resp.status_code != 200:
                logger.debug(
                    "AnimeTosho: torrent detail request failed for id=%d: HTTP %d",
                    entry_id,
                    resp.status_code,
                )
                return None
            return resp.json()
        except ProviderRateLimitError:
            raise
        except Exception as e:
            logger.debug("AnimeTosho: torrent detail fetch error for id=%d: %s", entry_id, e)
            return None

    def _process_entry(self, entry: dict, query: VideoQuery) -> list[SubtitleResult]:
        """Process a single AnimeTosho entry and extract subtitle attachments.

        The search feed does not include file listings — a second request to
        ``?show=torrent&id=<id>`` is required to get the ``files`` →
        ``attachments`` structure.
        """
        results = []

        title = entry.get("title", "")
        entry_id = entry.get("id", 0)
        entry_matches = match_entry(entry, query)
        if entry_matches is None:
            return []

        # Quick pre-filter: skip entries with no files at all
        if not entry.get("num_files", 0):
            return []

        # Fetch detailed torrent info to get file/attachment listing
        detail = self._fetch_torrent_detail(entry_id)
        if not detail:
            return []

        files = list(detail.get("files") or [])
        root_attachments = (detail.get("attachments") or []) if self.root_attachments else []
        if root_attachments:
            # Some torrent-detail responses put subtitle attachments on the
            # torrent instead of under a file. A torrent title that only names
            # a pack cannot tell us which episode owns those attachments.
            root_title = detail.get("title") or title
            root_matches = match_release(root_title, query, allow_pack=False)
            if root_matches is None and root_title != title:
                root_title = title
                root_matches = match_release(root_title, query, allow_pack=False)

            episode_is_proven = query.episode is None or (
                root_matches is not None and "episode" in root_matches
            )
            if root_matches is not None and episode_is_proven:
                files.append({"filename": root_title, "attachments": root_attachments})
            else:
                logger.debug(
                    "AnimeTosho: skipping %d root attachments for ambiguous entry %s",
                    len(root_attachments),
                    title,
                )

        if not files:
            return []

        for f in files:
            file_title = (
                (f.get("filename") or f.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1]
            )
            file_matches = match_release(file_title, query, require_title=False)
            if file_matches is None:
                continue
            if query.episode is not None and "episode" not in file_matches:
                # Only a single-file release can inherit the feed's episode.
                if len(files) != 1 or "episode" not in entry_matches:
                    continue
                file_matches = file_matches | entry_matches
            for attachment in f.get("attachments", []):
                if attachment.get("type") != "subtitle":
                    continue

                attach_id = attachment.get("id")
                if not attach_id:
                    continue

                info = attachment.get("info", {})
                # .org spells these lang/codec/name; .xyz renamed them to
                # language_code/format/language. Read either.
                lang_raw = info.get("lang") or info.get("language_code") or ""
                # A track's own tag decides, whatever the language: "vie"
                # missing from a short table fell through to the filename
                # guess, whose default is "en" (prod 2026-11-07, Vietnamese
                # saved as English). An unknown tag stays unknown and matches
                # no wanted language.
                tag = lang_raw.strip().lower()
                lang = normalize_language_code(tag) if tag not in _UNTAGGED else ""

                # Derive codec/extension from info.codec or attachment-level filename
                codec = (info.get("codec") or info.get("format") or "").upper()
                codec_ext_map = {"ASS": ".ass", "SSA": ".ssa", "SRT": ".srt", "SUBRIP": ".srt"}
                ext = codec_ext_map.get(codec, "")
                # Fall back: check if attachment has a top-level filename field
                raw_filename = attachment.get("filename", "") or ""
                if not ext and raw_filename:
                    ext = os.path.splitext(raw_filename)[1].lower()

                if not ext:
                    continue  # unknown subtitle type — skip

                fmt = _FORMAT_MAP.get(ext, SubtitleFormat.UNKNOWN)

                # Build a descriptive filename: track_name.lang.ext
                # P2: sanitize API-provided track_name before using in filename
                from werkzeug.utils import secure_filename as _sf

                track_name = (
                    info.get("name")
                    or info.get("language")
                    or f"track{info.get('tracknum', attach_id)}"
                )
                safe_track = _sf(track_name) or f"track{attach_id}"
                filename = f"{safe_track}.{lang_raw or lang}.{ext.lstrip('.')}"

                # Language fall back to filename heuristic if not in ISO table
                if not lang:
                    lang = _detect_language(filename, title)

                # Filter by requested languages
                if query.languages and lang not in query.languages:
                    continue

                # Download URL: XZ-compressed attachment. .xyz shards its
                # storage by an internal file id that the attachment id does
                # not yield, so the response carries the URL and we use it.
                raw_url = attachment.get("url")
                download_url = _storage_url(raw_url)
                if raw_url and not download_url:
                    logger.debug("AnimeTosho: skipping attachment %s, url %s", attach_id, raw_url)
                    continue
                download_url = download_url or _attachment_url(attach_id)

                # Build matches
                matches = entry_matches | file_matches
                if query.release_group and query.release_group.lower() in title.lower():
                    matches.add("release_group")
                for res in ["1080p", "720p", "480p", "2160p"]:
                    if res in title:
                        if query.resolution == res:
                            matches.add("resolution")
                        break

                result = SubtitleResult(
                    provider_name=self.name,
                    subtitle_id=f"{entry_id}:{attach_id}",
                    language=lang,
                    format=fmt,
                    filename=filename,
                    download_url=download_url,
                    release_info=title,
                    matches=matches,
                    provider_data={
                        "entry_id": entry_id,
                        "entry_title": title,
                        "attach_id": attach_id,
                        "is_xz": True,
                        # The raw MKV track name and forced flag: the filename
                        # above went through secure_filename, which turns
                        # "Signs & Songs" into "Signs__Songs".
                        "track_name": info.get("name") or "",
                        "track_forced": bool(info.get("forced")),
                    },
                )
                results.append(result)

        return results

    # _detect_language moved to providers/animetosho_parsers.py (module-level
    # function imported above). The in-class method no longer exists; call
    # sites use the imported name directly.

    def result_for_download(self, subtitle_id: str, language: str = "") -> SubtitleResult:
        """Recover the attachment URL from a stored id — AnimeTosho downloads by URL.

        The id a search hands out is ``entry_id:attach_id``. On the old
        animetosho.org that was enough: the URL was derived from ``attach_id``
        alone. animetosho.xyz shards storage by an internal file id, so the
        URL has to come back from the API. We ask, and fall back to the
        derivation when there is no session or the entry is gone — better a
        stale guess than a result that reaches ``download()`` with an empty
        ``download_url`` and dies there.
        """
        entry_raw, _, attach_raw = subtitle_id.partition(":")
        try:
            entry_id, attach_id = int(entry_raw), int(attach_raw)
        except ValueError:
            raise ValueError(
                f"AnimeTosho subtitle_id must be 'entry_id:attach_id', got {subtitle_id!r}"
            ) from None

        download_url = self._lookup_attachment_url(entry_id, attach_id) or _attachment_url(
            attach_id
        )

        return SubtitleResult(
            provider_name=self.name,
            subtitle_id=subtitle_id,
            language=language,
            download_url=download_url,
            provider_data={"entry_id": entry_id, "attach_id": attach_id, "is_xz": True},
        )

    def _lookup_attachment_url(self, entry_id: int, attach_id: int) -> str | None:
        """Ask the API for the URL of one attachment, or None if it cannot say."""
        if not self.session:
            return None
        detail = self._fetch_torrent_detail(entry_id)
        if not detail:
            return None
        holders = [*detail.get("files", []), detail]  # root attachments: see _process_entry
        for holder in holders:
            for attachment in holder.get("attachments", []) or []:
                if attachment.get("id") == attach_id:
                    return _storage_url(attachment.get("url"))
        return None

    def download(self, result: SubtitleResult) -> bytes:
        if not self.session:
            raise RuntimeError("AnimeTosho not initialized")

        url = result.download_url
        if not url:
            raise ValueError("No download URL")

        # P1: Validate download URL against allowlist
        url_ok, url_err = validate_download_url(url, self.name)
        if not url_ok:
            raise ProviderError(f"AnimeTosho download URL rejected: {url_err}")

        try:
            # P5: 50 MB streaming cap
            content = _stream_download(
                self.session, url, timeout=self.timeout, provider_name=self.name
            )
        except ProviderRateLimitError:
            raise
        except Exception as e:
            raise RuntimeError(f"AnimeTosho download failed: {e}") from e

        # Handle XZ compression
        if result.provider_data.get("is_xz") or url.endswith(".xz"):
            content = _decompress_xz(content)

        # Handle ZIP if the downloaded file is actually a ZIP
        if content[:4] == b"PK\x03\x04":
            entries = extract_subtitles_from_zip(content)
            if entries:
                # extract_subtitles_from_zip already applies _safe_basename (P2)
                name, content = entries[0]
                result.filename = name
                ext = os.path.splitext(name)[1].lower()
                result.format = _FORMAT_MAP.get(ext, SubtitleFormat.UNKNOWN)

        result.content = content
        logger.info("AnimeTosho: downloaded %s (%d bytes)", result.filename, len(content))
        return content
