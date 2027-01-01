"""Find saved subtitles whose release names another episode than their video.

The episode gate keeps a search from picking another episode's subtitle, but
it only sees new searches. Before it (and before the season checks of
OpenSubtitles in 1.14.6 and AnimeTosho in 1.14.2), season-1 subtitles were
saved for season-2 episodes — Clevatess S02E05/E06/E10/E12 on prod — and a
saved subtitle is never looked at again.

The audit reads, for each video and language, the release the newest
automatic download won with (from its decision log) and asks the search's
own gate about it, with Sonarr's absolute number and episode title as the
search has them. Only an explicit contradiction is reported ("S01E12" for
S02E12); a name without numbering, a bare number the season may own, or a
bare number under "Part 2" whose cour split the season size can't tell is
not. A hash match identified
the file and is trusted.

Requeueing hands each finding to the same quarantine a rejected sync uses:
the subtitle is blocked for that video only, the file goes to the
subtitle trash, and the episode is searched again.
"""

from __future__ import annotations

import json
import logging
import os
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

logger = logging.getLogger(__name__)

# Rows loaded per query once the newest downloads are picked.
_LOAD_CHUNK = 500

_SIDECAR_FORMATS = ("ass", "srt", "ssa", "vtt")


@dataclass(frozen=True)
class WrongEpisodeFinding:
    video: str
    sidecar: str
    language: str
    provider: str
    subtitle_id: str
    release: str
    reason: str
    format_changed: bool = False
    #: The one other episode of the video's own season that the release names, if any.
    named_episode: int | None = None
    #: SHA-256 of the sidecar when the audit read it: a repair acts only on that very file.
    sidecar_sha: str | None = None
    #: The file is newer than the download and no recorded hash proves it is still the
    #: downloaded one. Reported, but only a deliberate pick acts on it (never a bulk run).
    unverified: bool = False

    @property
    def identity(self):
        from services.suspect_sidecars import _norm

        return _norm(self.video), self.language, self.provider, str(self.subtitle_id)

    def as_dict(self) -> dict:
        from services.suspect_sidecars import _download_vouching_for

        converted = False
        if self.format_changed:
            try:
                converted = bool(_download_vouching_for(self.sidecar, self.identity))
            except (OSError, ValueError):
                pass
        return dict(self.__dict__, converted=converted)


def _video_numbering(video: str) -> tuple[int, list[int]] | None:
    """Season and every episode the video holds ("S05E01-E03" holds three)."""
    from providers.episode_gate import parse_claims

    claims = parse_claims(os.path.basename(video))
    if not claims.season_episodes:
        return None
    season, episodes = claims.season_episodes[0]
    return season, sorted(episodes)


def _named_episode(season: int, episodes: list[int], *names: str) -> int | None:
    """The single other episode of ``season`` that every name with an episode agrees on."""
    from providers.episode_gate import parse_claims

    named = {
        (claimed_season, tuple(sorted(claimed)))
        for name in names
        if name
        for claimed_season, claimed in parse_claims(name).season_episodes
    }
    if len(named) != 1:
        return None
    ((claimed_season, claimed),) = named
    if claimed_season != season or len(claimed) != 1 or claimed[0] in episodes:
        return None
    return claimed[0]


def _absolute_from_sizes(season: int, episode: int, sizes: dict | None) -> int | None:
    """The episode's absolute number from the sizes of the seasons before it, if all are known."""
    earlier = [(sizes or {}).get(s) for s in range(1, season)]
    if not earlier or not all(earlier):
        return None
    return sum(earlier) + episode


def _may_be_absolute(
    season: int, episode: int, *names: str, season_sizes: dict | None = None
) -> bool:
    """Whether an S01 number in the names could be this episode's absolute number.

    The search knows Sonarr's absolute number and accepts S01E<absolute>; the
    audit does not, so for a later season it leaves S01E<n> alone whenever n is
    past the episode's own number. S01E12 for S02E12 is season 1's twelfth;
    S01E17 for S02E05 may well be the seventeenth episode overall.

    When the sizes of the earlier seasons are known, the absolute number is
    their sum plus the episode, and only that number can be absolute: with a
    26-episode season 1, S02E05 is the 31st overall, so S01E16 is season 1's
    sixteenth.
    """
    from providers.episode_gate import parse_claims

    if season <= 1:
        return False
    absolute = _absolute_from_sizes(season, episode, season_sizes)
    for name in names:
        for claimed_season, episodes in parse_claims(name).season_episodes:
            if claimed_season != 1:
                continue
            if absolute is None and max(episodes) > episode:
                return True
            if absolute is not None and absolute in episodes:
                return True
    return False


def _sidecar_for(video: str, language: str, fmt: str | None) -> str | None:
    # A provider download vouches for the main file only. Never assign
    # its release to an SDH, forced or other alternate track beside it.
    from services.sidecar_lookup import matching_sidecars

    candidates = matching_sidecars(video, language)
    for ext in dict.fromkeys([(fmt or "").lower(), *_SIDECAR_FORMATS]):
        for path, parsed in candidates:
            if parsed.extension == ext and not parsed.modifiers:
                return path
    return None


def _winner(decision_log_json: str | None) -> tuple[str, str]:
    try:
        final = (json.loads(decision_log_json or "{}") or {}).get("final") or {}
    except (TypeError, ValueError):
        return "", ""
    return str(final.get("filename") or ""), str(final.get("release_info") or "")


def _breakdown_keys(score_breakdown: str | None) -> set[str]:
    try:
        return set((json.loads(score_breakdown or "{}") or {}).keys())
    except (TypeError, ValueError, AttributeError):
        return set()


def _newest_provider_downloads(language: str | None, paths=None) -> list:
    from db.models.providers import SubtitleDownload
    from extensions import db

    # Pick the newest row per (video, language) from the key columns only;
    # whole rows with their decision logs cost a large history hundreds of
    # megabytes, which a Pi does not have. The winners are loaded after.
    keys = db.session.query(
        SubtitleDownload.id,
        SubtitleDownload.file_path,
        SubtitleDownload.language,
        SubtitleDownload.source,
    )
    if paths is not None:
        keys = keys.filter(SubtitleDownload.file_path.in_(paths))
    if language:
        keys = keys.filter(SubtitleDownload.language == language)
    newest: dict[tuple[str, str], tuple[int, str | None]] = {}
    for row_id, file_path, lang, source in keys.order_by(
        SubtitleDownload.downloaded_at.desc(), SubtitleDownload.id.desc()
    ):
        newest.setdefault((file_path, lang), (row_id, source))
    wanted_ids = [
        row_id for row_id, source in newest.values() if (source or "provider") == "provider"
    ]
    rows = []
    for start in range(0, len(wanted_ids), _LOAD_CHUNK):
        chunk = wanted_ids[start : start + _LOAD_CHUNK]
        rows.extend(db.session.query(SubtitleDownload).filter(SubtitleDownload.id.in_(chunk)))
    return rows


class _SonarrEpisodes:
    """Sonarr's absolute number and title for a video, looked up on demand.

    The search gate gets both from Sonarr; without them the audit took
    "Shingeki no Kyojin - 60" for S04E01 and "S03E39 Game Start" for S03E01
    as other episodes (prod 1.17.0-rc.4). Only contradicted videos are looked
    up: the series list once, each series' episodes once.
    """

    def __init__(self):
        self._client = False  # not fetched yet
        self._series: list | None = None
        self._episodes: dict[int, dict[tuple[int, int], tuple[int | None, str, int | None]]] = {}
        self._aliases: dict[int, list[tuple[str, int | None, int | None]]] = {}
        self._titles: dict[int, str] = {}

    def _sonarr(self):
        if self._client is False:
            try:
                from sonarr_client import get_sonarr_client

                self._client = get_sonarr_client()
            except Exception as exc:  # noqa: BLE001 — the audit works without Sonarr
                logger.debug("wrong-episode audit: no Sonarr: %s", exc)
                self._client = None
        return self._client

    def lookup(self, video: str, season: int, episode: int) -> dict:
        """{"absolute", "title", "scene_season", "aliases"} for the video's episode."""
        from services.suspect_sidecars import _arr_owner
        from sonarr_client import series_aliases

        sonarr = self._sonarr()
        if sonarr is None:
            return {}
        if self._series is None:
            self._series = sonarr.get_series() or []
        owner = _arr_owner(video, self._series, [])
        if owner is None:
            return {}
        series_id = owner[1]
        if series_id not in self._aliases:
            series = next((s for s in self._series if s.get("id") == series_id), {})
            self._aliases[series_id] = series_aliases(series)
            self._titles[series_id] = series.get("title") or ""
        if series_id not in self._episodes:
            self._episodes[series_id] = {
                (e.get("seasonNumber"), e.get("episodeNumber")): (
                    e.get("absoluteEpisodeNumber"),
                    e.get("title") or "",
                    e.get("sceneSeasonNumber"),
                )
                for e in sonarr.get_episodes(series_id) or []
            }
        episodes = self._episodes[series_id]
        absolute, title, scene = episodes.get((season, episode), (None, "", None))
        return {
            "absolute": absolute,
            "title": title,
            "scene_season": scene,
            "season_size": sum(1 for s, _e in episodes if s == season) or None,
            "season_sizes": dict(Counter(s for s, _e in episodes)),
            "aliases": self._aliases[series_id],
            "series_title": self._titles[series_id],
        }


class _StandaloneEpisodes:
    """What the standalone library knows about a video's episode (gap 4).

    No Sonarr: the owning standalone series (deepest folder), its AniDB
    absolute number when the TVDB->AniDB mapping knows it, and how many
    episode files the season has. ``standalone_anime`` marks an anime series,
    whose releases commonly number episodes absolutely.
    """

    def __init__(self):
        self._series: list | None = None
        self._sizes: dict[int, dict[int, int]] = {}

    def _owner(self, video: str) -> dict | None:
        from db.standalone import get_standalone_series
        from security_utils import is_safe_path

        if self._series is None:
            self._series = get_standalone_series() or []
        best, best_len = None, -1
        for series in self._series:
            folder = series.get("folder_path") or ""
            if folder and len(folder) > best_len and is_safe_path(video, folder):
                best, best_len = series, len(folder)
        return best

    def _season_size(self, series_id: int, season: int) -> int | None:
        if series_id not in self._sizes:
            from db.repositories.standalone_episodes import StandaloneEpisodeRepository

            sizes: dict[int, int] = {}
            for row in StandaloneEpisodeRepository().get_episodes_for_series(series_id):
                if row.get("season") is not None:
                    sizes[row["season"]] = sizes.get(row["season"], 0) + 1
            self._sizes[series_id] = sizes
        return self._sizes[series_id].get(season)

    def lookup(self, video: str, season: int, episode: int) -> dict:
        series = self._owner(video)
        if series is None:
            return {}
        absolute = None
        if series.get("tvdb_id"):
            try:
                from db.repositories.anidb import AnidbRepository

                absolute = AnidbRepository().get_anidb_absolute(series["tvdb_id"], season, episode)
            except Exception as exc:  # noqa: BLE001 — the audit works without AniDB
                logger.debug("wrong-episode audit: AniDB lookup failed: %s", exc)
        return {
            "absolute": absolute,
            "title": "",
            "scene_season": None,
            "season_size": self._season_size(series["id"], season),
            "aliases": [],
            "series_title": series.get("title") or "",
            "standalone_anime": bool(series.get("is_anime")),
        }


class _EpisodeMetadata:
    """Sonarr's metadata for a video, else the standalone library's."""

    def __init__(self):
        self._sonarr = _SonarrEpisodes()
        self._standalone = _StandaloneEpisodes()

    def lookup(self, video: str, season: int, episode: int) -> dict:
        meta = self._sonarr.lookup(video, season, episode)
        if meta:
            return meta
        try:
            return self._standalone.lookup(video, season, episode)
        except Exception as exc:  # noqa: BLE001 — no metadata is a valid answer
            logger.debug("wrong-episode audit: standalone lookup failed: %s", exc)
            return {}


def _may_be_absolute_anime(season: int, episode: int, size: int | None, *names: str) -> bool:
    """Whether an anime release may number this episode absolutely.

    Without an absolute number to compare: a bare number past the episode's
    own ("One Piece - 892" for S21E01), or an SxxEyy of the video's season
    past the season's episode count ("S03E40" for S03E01 of a 25-episode
    season). A number inside the season is still another episode.
    """
    from providers.episode_gate import parse_claims

    for name in names:
        if not name:
            continue
        claims = parse_claims(name)
        if claims.bare and min(claims.bare) > episode:
            return True
        for claimed_season, episodes in claims.season_episodes:
            if claimed_season == season and size and min(episodes) > size:
                return True
    return False


def _bare_split_cour(*names: str) -> bool:
    """A bare number under "Part 2" / "2nd Season": only the cour split says which episode."""
    from providers.episode_gate import parse_claims

    claims = [parse_claims(name) for name in names if name]
    return not any(c.season_episodes or c.seasons for c in claims) and any(
        c.vague_season and c.bare for c in claims
    )


def _has_scoped_title(*names: str) -> bool:
    """A bare number after a series title that Sonarr might scope to a season."""
    from providers.episode_gate import parse_claims

    return any(
        (claims := parse_claims(name)).bare and claims.title_words and not claims.season_episodes
        for name in names
        if name
    )


def _rewritten_after(row) -> bool:
    """Whether the file on disk came from elsewhere (extracted, restored) after the download.

    The release the download won with then describes a file that is no longer there.
    """
    from services.foreign_tracks.sidecars import _aware, _latest_origin

    origin = _latest_origin(row.file_path, row.language)
    return (
        origin is not None
        and origin.origin != "resync"
        and _aware(origin.recorded_at) >= _aware(row.downloaded_at)
    )


#: How long after ``downloaded_at`` the download pipeline may still write the file.
_WRITE_TOLERANCE = timedelta(minutes=10)


def _replaced_since_download(row, sidecar: str) -> str:
    """``"replaced"``, ``"unverified"`` or ``""``: is the file on disk still the download's?

    ``"replaced"``: a recorded hash of the download's bytes differs, which proves it.
    ``"unverified"``: no hash was recorded and the file is newer than the download. A
    clock cannot tell a replacement from a restore, a copy or a media-server touch (one
    prod library had a thousand files stamped with one day), so the finding is shown
    but never acted on in bulk.

    A file replaced by another tool, by hand or through another application
    carries no Sublarr record, so the release the download won with describes a
    file that is gone. A resync after the download keeps the release valid and
    moves the trusted time to its own record.
    """
    from db.models.cleanup import SubtitleHash
    from extensions import db
    from services.foreign_tracks.sidecars import _aware, _latest_origin
    from services.suspect_sidecars import _file_digest

    try:
        written = datetime.fromtimestamp(os.stat(sidecar).st_mtime, UTC)
    except OSError:
        return ""
    trusted_at = _aware(row.downloaded_at)
    origin = _latest_origin(row.file_path, row.language)
    # A resync from before this download says nothing about the file this download wrote.
    resynced = (
        origin is not None
        and origin.origin == "resync"
        and _aware(origin.recorded_at) >= trusted_at
    )
    if resynced:
        trusted_at = _aware(origin.recorded_at)
    recorded = (
        db.session.query(SubtitleHash.download_output_sha).filter_by(file_path=sidecar).scalar()
    )
    if recorded and not resynced:
        # The bytes the pipeline finished with: no clock needed.
        return "replaced" if _file_digest(sidecar) != recorded else ""
    return "unverified" if written > trusted_at + _WRITE_TOLERANCE else ""


def _finding_for(row, sonarr: _SonarrEpisodes | _EpisodeMetadata) -> WrongEpisodeFinding | None:
    from providers.base import SubtitleFormat, SubtitleResult, VideoQuery
    from providers.episode_gate import episode_gate_reason
    from services.suspect_sidecars import _file_digest, is_suspect_sidecar

    numbering = _video_numbering(row.file_path)
    if numbering is None:
        return None
    filename, release = _winner(row.decision_log_json)
    if not (filename or release):
        return None
    sidecar = _sidecar_for(row.file_path, row.language, row.format)
    if sidecar is None or is_suspect_sidecar(sidecar) or _rewritten_after(row):
        return None
    changed = _replaced_since_download(row, sidecar)
    if changed == "replaced":
        return None

    season, episodes = numbering
    episode = episodes[0]
    result = SubtitleResult(
        provider_name=row.provider_name,
        subtitle_id=str(row.subtitle_id),
        language=row.language,
        format=SubtitleFormat.UNKNOWN,
        filename=filename,
        release_info=release,
        matches=_breakdown_keys(row.score_breakdown),
    )
    query = VideoQuery(file_path=row.file_path, season=season, episode=episode, episodes=episodes)
    reason = episode_gate_reason(result, query)
    if _bare_split_cour(filename, release):
        return None
    meta: dict = {}
    if reason.startswith("names "):
        # Sonarr's absolute number and title only clear a contradiction: a
        # bare number its absolute rejects is still often the right episode
        # ("Psycho-Pass 2 - 01"; prod 1.17.0-rc.5: 140 such false findings).
        meta = sonarr.lookup(row.file_path, season, episode)
        absolute = meta.get("absolute")
        if meta:
            query.sonarr_absolute_episode = absolute
            query.title = meta["title"]
            query.series_aliases = meta["aliases"]
            query.scene_season = meta["scene_season"]
            query.season_size = meta["season_size"]
            query.series_title = meta["series_title"]
            reason = episode_gate_reason(result, query)
    elif _has_scoped_title(filename, release):
        # A title Sonarr scopes to another season is evidence by itself:
        # "Dr Stone - Science Future - 10" (season 4) saved for S03E10.
        meta = sonarr.lookup(row.file_path, season, episode)
        absolute = meta.get("absolute")
        query.series_aliases = meta.get("aliases") or []
        query.scene_season = meta.get("scene_season")
        query.season_size = meta.get("season_size")
        query.series_title = meta.get("series_title") or ""
        reason = episode_gate_reason(result, query)
        if "by its title" not in reason:
            return None
    else:
        return None
    # Only what the name contradicts; "no episode evidence" says nothing about
    # a subtitle that was already watched against its video.
    if not reason.startswith("names "):
        return None
    if absolute is None and _may_be_absolute(
        season, episode, filename, release, season_sizes=meta.get("season_sizes")
    ):
        return None
    if (
        absolute is None
        and meta.get("standalone_anime")
        and _may_be_absolute_anime(season, episode, meta.get("season_size"), filename, release)
    ):
        return None
    return WrongEpisodeFinding(
        video=row.file_path,
        sidecar=sidecar,
        format_changed=(row.format or "").lower() != os.path.splitext(sidecar)[1][1:].lower(),
        language=row.language,
        provider=row.provider_name,
        subtitle_id=str(row.subtitle_id),
        release=release or filename,
        reason=reason,
        named_episode=_named_episode(season, episodes, filename, release),
        sidecar_sha=_file_digest(sidecar),
        unverified=changed == "unverified",
    )


def scan_wrong_episodes(language: str | None = None, *, paths=None) -> list[WrongEpisodeFinding]:
    """Saved automatic downloads whose winning release names another episode."""
    findings = []
    sonarr = _EpisodeMetadata()
    for row in (
        _newest_provider_downloads(language)
        if paths is None
        else _newest_provider_downloads(language, paths)
    ):
        try:
            finding = _finding_for(row, sonarr)
        except Exception as exc:  # noqa: BLE001 — one odd row must not stop the audit
            logger.debug("wrong-episode audit: skipped %s: %s", row.file_path, exc)
            continue
        if finding is not None:
            findings.append(finding)
    findings.sort(key=lambda f: f.video)
    return findings


def _still_the_scanned_file(finding: WrongEpisodeFinding) -> bool:
    """Whether the sidecar still holds the bytes the audit judged.

    A file replaced between the scan and the repair is not the one the release
    was held against: block, move and trash must all leave it alone.
    """
    from services.suspect_sidecars import _file_digest

    return bool(finding.sidecar_sha) and _file_digest(finding.sidecar) == finding.sidecar_sha


def requeue_findings(findings: list[WrongEpisodeFinding], *, allow_unverified: bool = False) -> int:
    """Move each finding into the episode it names, else quarantine it; returns the count handled.

    An unverified finding is acted on only when the caller says the user picked it.
    """
    from services.sidecar_move import move_wrong_sidecar
    from services.suspect_sidecars import quarantine_wrong_sidecar, requeue_videos

    quarantined = []
    for finding in findings:
        if finding.unverified and not allow_unverified:
            continue
        if not _still_the_scanned_file(finding):
            logger.info(
                "wrong-episode audit: %s changed since the scan, left alone", finding.sidecar
            )
            continue
        if move_wrong_sidecar(finding):
            quarantined.append((finding.video, finding.language))
            continue
        reason = f"release {finding.release!r} {finding.reason}"
        if quarantine_wrong_sidecar(
            finding.sidecar,
            finding.video,
            reason,
            requeue=False,
            expected=finding.identity,
            expected_sha256=finding.sidecar_sha,
        ):
            quarantined.append((finding.video, finding.language))
    # One rescan per series, not one per episode.
    requeue_videos(quarantined)
    done = len(quarantined)
    logger.info("wrong-episode audit: %d of %d findings requeued", done, len(findings))
    return done
