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
    #: The evidence has a gap (see ``unverified_reason``). Reported, but only a deliberate
    #: pick acts on it (never a bulk run).
    unverified: bool = False
    #: ``"file"``: nothing proves the file is still the downloaded one. ``"numbering"``: the
    #: release's number may be this episode's absolute one, and no library says so or not.
    unverified_reason: str = ""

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
    from services.sidecar_lookup import is_exact_language, matching_sidecars

    candidates = [
        (path, parsed)
        for path, parsed in matching_sidecars(video, language)
        if is_exact_language(parsed.language, language)
    ]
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
    from sqlalchemy import func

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
    ).filter(
        # A forced or SDH download wrote another file: its release must neither stand for
        # the full track nor hide the one that does.
        func.coalesce(SubtitleDownload.subtitle_type, "full") == "full"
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
        from services.sonarr_library import SonarrLibrary

        self._library = SonarrLibrary()

    def lookup(self, video: str, season: int, episode: int) -> dict:
        """{"absolute", "title", "scene_season", "aliases"} for the video's episode.

        Raises ``SonarrUnavailableError`` when a configured Sonarr does not answer.
        """
        from services.sonarr_library import season_sizes
        from sonarr_client import series_aliases

        owner = self._library.series_of(video)
        if owner is None:
            return {}
        rows = self._library.episodes_of(owner)
        row = next(
            (
                e
                for e in rows
                if (e.get("seasonNumber"), e.get("episodeNumber")) == (season, episode)
            ),
            {},
        )
        series = owner[1]
        return {
            "absolute": row.get("absoluteEpisodeNumber"),
            "title": row.get("title") or "",
            "scene_season": row.get("sceneSeasonNumber"),
            "season_size": sum(1 for e in rows if e.get("seasonNumber") == season) or None,
            "season_sizes": season_sizes(rows),
            "aliases": series_aliases(series),
            "series_title": series.get("title") or "",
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
#: No clock of a media share is further off than this.
_CLOCK_SKEW = timedelta(days=1)


def _replaced_since_download(row, sidecar: str) -> str:
    """``"replaced"``, ``"unverified"`` or ``""``: is the file on disk still the download's?

    ``"replaced"``: a recorded hash of the download's bytes differs, which proves it, or
    the file was there long before the download: nothing dates a file back that far, so
    the download wrote another one. Thirteen of fourteen findings of one library were
    files of this kind, and those read were the right episode.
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
    if written > trusted_at + _WRITE_TOLERANCE:
        return "unverified"
    early = _aware(row.downloaded_at) - written
    if early > _CLOCK_SKEW:
        return "replaced"
    return "unverified" if early > _WRITE_TOLERANCE else ""


#: No season counts fewer episodes than this when asking whether a number could be absolute.
_SHORTEST_SEASON = 6


def could_be_absolute(season: int, episode: int, claimed: int) -> bool:
    """Whether ``claimed`` is far enough past the episode to count the seasons before it.

    "S03E40" for S03E02 may be the 40th episode overall. "S02E06" for S02E05 may not: that
    would take a first season of one episode.
    """
    return season > 1 and claimed - episode >= _SHORTEST_SEASON * (season - 1)


def _own_numbers(season: int, *names: str) -> set[int]:
    """The numbers the names give this season or no season at all."""
    from providers.episode_gate import parse_claims

    numbers: set[int] = set()
    for name in filter(None, names):
        claims = parse_claims(name)
        for claimed_season, episodes in claims.season_episodes:
            if claimed_season == season:
                numbers |= episodes
        if not claims.season_episodes and (not claims.seasons or season in claims.seasons):
            numbers |= claims.bare
    return numbers


#: A one-word title shorter than this is weak alone ("Hope"), and too short to use below 4.
_CLEAR_TITLE, _SHORTEST_TITLE = 8, 4


def _same_title(video: str, season: int, episode: int, *names: str) -> bool:
    """Whether a name states the title the video's own name carries.

    A short single word counts only together with a number that could be absolute.
    """
    from providers.episode_gate import shared_episode_title

    numbers = _own_numbers(season, *names)
    for name in filter(None, names):
        title = shared_episode_title(os.path.basename(video), name)
        if len(title) >= _CLEAR_TITLE or " " in title:
            return True
        if len(title) >= _SHORTEST_TITLE and any(
            could_be_absolute(season, episode, n) for n in numbers
        ):
            return True
    return False


def _numbering_verdict(season: int, episode: int, meta: dict, filename: str, release: str) -> str:
    """Weigh a contradiction without Sonarr's absolute number.

    ``"clear"``: the name gives the episode's absolute number. ``"unknown"``: it may.
    ``""``: the contradiction stands.
    """
    if meta.get("absolute") is not None:
        return ""
    if _may_be_absolute(
        season, episode, filename, release, season_sizes=meta.get("season_sizes")
    ) or (
        meta.get("standalone_anime")
        and _may_be_absolute_anime(season, episode, meta.get("season_size"), filename, release)
    ):
        return "clear"
    if meta.get("standalone_anime") is False:
        return ""  # the library knows the series, and it is no anime
    numbers = _own_numbers(season, filename, release)
    absolute = _absolute_from_sizes(season, episode, meta.get("season_sizes"))
    if absolute is not None:
        if absolute not in numbers:
            return ""
        # A number the season itself can hold may as well be that other episode.
        return "clear" if absolute > (meta.get("season_size") or 0) else "unknown"
    return "unknown" if any(could_be_absolute(season, episode, n) for n in numbers) else ""


def _gate_reason(result, query, meta: dict) -> str:
    from providers.episode_gate import episode_gate_reason

    query.sonarr_absolute_episode = meta["absolute"]
    query.title = meta["title"]
    query.series_aliases = meta["aliases"]
    query.scene_season = meta["scene_season"]
    query.season_size = meta["season_size"]
    query.series_title = meta["series_title"]
    return episode_gate_reason(result, query)


def _contradiction(row, filename: str, release: str, metadata: _EpisodeMetadata):
    """``(reason, numbering unknown)`` when the release names another episode, else None."""
    from providers.base import SubtitleFormat, SubtitleResult, VideoQuery
    from providers.episode_gate import episode_gate_reason
    from services.sonarr_library import SonarrUnavailableError

    season, episodes = _video_numbering(row.file_path)
    result = SubtitleResult(
        provider_name=row.provider_name,
        subtitle_id=str(row.subtitle_id),
        language=row.language,
        format=SubtitleFormat.UNKNOWN,
        filename=filename,
        release_info=release,
        matches=_breakdown_keys(row.score_breakdown),
    )
    query = VideoQuery(
        file_path=row.file_path, season=season, episode=episodes[0], episodes=episodes
    )
    reason = episode_gate_reason(result, query)
    if _bare_split_cour(filename, release):
        return None
    if not reason.startswith("names "):
        # A title Sonarr scopes to another season is evidence by itself:
        # "Dr Stone - Science Future - 10" (season 4) saved for S03E10.
        if not _has_scoped_title(filename, release):
            return None
        try:
            meta = metadata.lookup(row.file_path, season, episodes[0])
        except SonarrUnavailableError:
            return None  # only Sonarr can scope a title
        if not meta:
            return None
        reason = _gate_reason(result, query, {**meta, "absolute": None, "title": ""})
        if not reason.startswith("names ") or "by its title" not in reason:
            return None
        verdict = _numbering_verdict(season, episodes[0], meta, filename, release)
        return None if verdict == "clear" else (reason, False)
    if _same_title(row.file_path, season, episodes[0], filename, release):
        return None
    unknown = False
    # Sonarr's absolute number and title only clear a contradiction: a bare number its
    # absolute rejects is still often the right episode ("Psycho-Pass 2 - 01"; prod
    # 1.17.0-rc.5: 140 such false findings). Any episode of a multi-episode video may
    # be the one the release names.
    stands = ""
    for episode in episodes:
        query.episode = episode
        try:
            meta = metadata.lookup(row.file_path, season, episode)
        except SonarrUnavailableError as exc:
            logger.debug("wrong-episode audit: Sonarr gave no answer: %s", exc)
            # Its title or absolute number could still clear this one.
            meta, unknown = {}, True
        if meta:
            judged = _gate_reason(result, query, meta)
            if not judged.startswith("names "):
                return None
        else:
            judged = reason
        verdict = _numbering_verdict(season, episode, meta, filename, release)
        if verdict == "clear":
            return None
        unknown = unknown or verdict == "unknown"
        stands = stands or judged
    return stands, unknown


def _finding_for(row, metadata: _EpisodeMetadata) -> WrongEpisodeFinding | None:
    from services.suspect_sidecars import _file_digest, is_suspect_sidecar

    numbering = _video_numbering(row.file_path)
    if numbering is None:
        return None
    filename, release = _winner(row.decision_log_json)
    if not (filename or release):
        return None
    # The names first: nearly every row ends here, without touching the disk.
    contradiction = _contradiction(row, filename, release, metadata)
    if contradiction is None:
        return None
    reason, numbering_unknown = contradiction
    sidecar = _sidecar_for(row.file_path, row.language, row.format)
    if sidecar is None or is_suspect_sidecar(sidecar) or _rewritten_after(row):
        return None
    format_changed = (row.format or "").lower() != os.path.splitext(sidecar)[1][1:].lower()
    changed = _replaced_since_download(row, sidecar)
    if changed == "replaced":
        return None
    season, episodes = numbering
    why = "file" if changed else "numbering" if numbering_unknown else ""
    return WrongEpisodeFinding(
        video=row.file_path,
        sidecar=sidecar,
        format_changed=format_changed,
        language=row.language,
        provider=row.provider_name,
        subtitle_id=str(row.subtitle_id),
        release=release or filename,
        reason=reason,
        named_episode=_named_episode(season, episodes, filename, release),
        sidecar_sha=_file_digest(sidecar),
        unverified=bool(why),
        unverified_reason=why,
    )


def scan_wrong_episodes(language: str | None = None, *, paths=None) -> list[WrongEpisodeFinding]:
    """Saved automatic downloads whose winning release names another episode."""
    findings = []
    metadata = _EpisodeMetadata()
    for row in (
        _newest_provider_downloads(language)
        if paths is None
        else _newest_provider_downloads(language, paths)
    ):
        try:
            finding = _finding_for(row, metadata)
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
    from services.sidecar_move import UndoNotRecordedError, move_wrong_sidecar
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
        try:
            moved = move_wrong_sidecar(finding)
        except UndoNotRecordedError:
            logger.warning("wrong-episode audit: %s stays, no undo possible", finding.sidecar)
            continue
        if moved:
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
