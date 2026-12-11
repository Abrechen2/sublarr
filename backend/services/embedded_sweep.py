"""Stream sweep: every embedded text track as a sidecar, unwanted languages out of the container.

Extraction used to happen per wanted item only, so an English track of a video whose
English target counted as "satisfied by embedded" was never written next to the video
(Can a Boy-Girl Friendship Survive S01E01: embedded English ASS, only a German sidecar).
The sweep looks at the videos instead of the wanted items:

* every text track (ass/ssa/subrip/webvtt/mov_text) gets a sidecar, unless one exists;
* image tracks are never extracted, and reported as skipped;
* a track of a language the profile does not want may be removed from the container, but
  only when its sidecar exists, parses, and holds about as much dialogue as the track, and
  never so that no subtitle track is left.

Nothing here is new machinery: the keep-set is the foreign-track cleanup's
(``cleanup_keep_languages`` + ``keep_tags_for`` + the track policy), extraction is
``embedded_extractor.extract_streams`` and the removal is ``remux.remove_subtitle_streams``
with its backup into the trash dir. No language is hard-coded.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field

logger = logging.getLogger(__name__)

#: Codec -> sidecar format. Only text codecs can become a sidecar.
_TEXT_FORMATS = {
    "ass": "ass",
    "ssa": "ass",
    "subrip": "srt",
    "srt": "srt",
    "webvtt": "srt",
    "mov_text": "srt",
}
_IMAGE_CODECS = frozenset(
    {"hdmv_pgs_subtitle", "pgssub", "dvd_subtitle", "dvdsub", "dvb_subtitle", "xsub"}
)

#: The sidecar must hold at least this share of the track's dialogue lines before the
#: track may leave the container.
MIN_DIALOGUE_SHARE = 0.9
#: ... and at most this much more: a file with far more lines is another subtitle.
MAX_DIALOGUE_SHARE = 1 / MIN_DIALOGUE_SHARE
#: Share of the lines of sidecar and track that must start at the same time (both ways)
#: before the sidecar counts as that very track.
MIN_TIMING_SHARE = 0.9
# Share of the sidecar's spoken lines that the container track has word for word.
MIN_TEXT_SHARE = 0.9

_UND = "und"

ACTION_EXTRACT = "extract"
ACTION_EXTRACT_REMOVE = "extract_remove"
ACTION_REMOVE = "remove"
ACTION_KEEP = "keep"
ACTION_SKIP = "skip"
ACTIONS = (ACTION_EXTRACT, ACTION_EXTRACT_REMOVE, ACTION_REMOVE, ACTION_KEEP, ACTION_SKIP)


class SweepRefusedError(Exception):
    """A requested action is switched off in the settings."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class TrackPlan:
    """What the sweep intends for one subtitle track of one video."""

    stream_index: int | None
    sub_index: int
    language: str  # normalised ("und" when untagged)
    raw_language: str
    codec: str
    fmt: str | None  # "ass" | "srt" | None (image / unsupported)
    kind: str  # full | forced | sdh
    title: str
    extract: bool = False
    remove: bool = False
    action: str = ACTION_KEEP
    reason: str = ""
    sidecar: str | None = None  # the existing sidecar, or where the extraction will write

    def finalize(self) -> None:
        if self.extract and self.remove:
            self.action = ACTION_EXTRACT_REMOVE
        elif self.extract:
            self.action = ACTION_EXTRACT
        elif self.remove:
            self.action = ACTION_REMOVE

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class KeepRules:
    """The languages the video's profile keeps, resolved like the foreign-track cleanup does."""

    keep_langs: set[str]
    keep_tags: set[str]
    keep_und: bool
    policy: object


@dataclass
class VideoPlan:
    video: str
    tracks: list[TrackPlan] = field(default_factory=list)
    error: str = ""
    remove_blocked: str = ""  # why removal is off for the whole video, if it is
    #: The languages the profile keeps; None when the rules could not be resolved.
    keep_langs: set[str] | None = None

    def as_dict(self) -> dict:
        return {
            "video": self.video,
            "error": self.error,
            "remove_blocked": self.remove_blocked,
            "tracks": [t.as_dict() for t in self.tracks],
        }


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def _language(stream: dict) -> tuple[str, str]:
    """``(normalised, raw)`` language of a stream; an odd tag is "und"."""
    from config_language_data import normalize_language_code
    from services.embedded_extractor import _LANG_TAG_RE

    raw = ((stream.get("tags") or {}).get("language") or _UND).lower()
    if not _LANG_TAG_RE.match(raw):
        return _UND, _UND
    return (normalize_language_code(raw) or raw), raw


def _sidecar_for(video: str, language: str, fmt: str) -> str | None:
    """The sidecar of that language/format on disk (any alias), or an ass covering an srt."""
    from translator.output_paths import find_existing_target_file

    found = find_existing_target_file(video, language, fmt)
    if found is None and fmt == "srt":
        found = find_existing_target_file(video, language, "ass")
    return found


def _has_lines(path: str) -> bool:
    from subtitle_content import has_subtitle_lines

    return has_subtitle_lines(path)


def _tracks_of(streams: list[dict]) -> list[TrackPlan]:
    from services.foreign_tracks.select import classify_track

    tracks: list[TrackPlan] = []
    sub_index = 0
    for stream in streams:
        if stream.get("codec_type") != "subtitle":
            continue
        codec = (stream.get("codec_name") or "").lower()
        language, raw = _language(stream)
        tracks.append(
            TrackPlan(
                stream_index=stream.get("index"),
                sub_index=sub_index,
                language=language,
                raw_language=raw,
                codec=codec,
                fmt=_TEXT_FORMATS.get(codec),
                kind=classify_track(stream),
                title=str((stream.get("tags") or {}).get("title") or ""),
            )
        )
        sub_index += 1
    return tracks


def _skip(track: TrackPlan, reason: str) -> None:
    track.action, track.reason = ACTION_SKIP, reason


def _plan_extraction(video: str, tracks: list[TrackPlan]) -> None:
    """Mark which tracks get a sidecar. One sidecar name per (language, format): the best
    full (else SDH) track gets it; forced/signs variants and duplicates have no name of
    their own and stay where they are."""
    chosen: dict[tuple[str, str], TrackPlan] = {}
    for track in tracks:
        if track.fmt is None:
            _skip(
                track,
                "image_format"
                if track.codec in _IMAGE_CODECS
                else f"unsupported_codec:{track.codec}",
            )
            continue
        if track.kind == "forced":
            _skip(track, "forced_variant")
            continue
        key = (track.language, track.fmt)
        best = chosen.get(key)
        if best is None:
            chosen[key] = track
        elif best.kind == "sdh" and track.kind == "full":
            _skip(best, "duplicate_language_format")
            chosen[key] = track
        else:
            _skip(track, "duplicate_language_format")
    for (language, fmt), track in chosen.items():
        existing = _sidecar_for(video, language, fmt)
        if existing is None:
            track.extract = True
            track.reason = "no_sidecar"
            track.sidecar = f"{os.path.splitext(video)[0]}.{language}.{fmt}"
        elif _has_lines(existing):
            track.reason = "sidecar_exists"
            track.sidecar = existing
        else:
            # An empty or unreadable file under the name: not overwritten blindly.
            _skip(track, "sidecar_unusable")
            track.sidecar = existing


def _raw_tag(streams: list[dict], index: int) -> str:
    for stream in streams:
        if stream.get("index") == index:
            return ((stream.get("tags") or {}).get("language") or _UND).lower()
    return _UND


def _unwanted(streams: list[dict], rules: KeepRules) -> set[int]:
    """Stream indices of tracks whose LANGUAGE is not kept — the cleanup's own verdict.

    Variant verdicts (one_per_language) are not the sweep's business, and an untagged or
    unknown tag is never disposable (``filter_streams_safe_to_remove`` agrees).
    """
    from config_language_data import _REVERSE_LANGUAGE_TAGS
    from services.foreign_tracks.select import select_tracks

    verdicts = select_tracks(streams, rules.policy, rules.keep_tags, rules.keep_und, set())
    return {
        v.index
        for v in verdicts
        if not v.keep
        and v.reason == "stripped_language"
        and _raw_tag(streams, v.index) in _REVERSE_LANGUAGE_TAGS
    }


def _plan_removal(tracks: list[TrackPlan], streams: list[dict], rules: KeepRules | None) -> str:
    """Mark removal candidates. Returns why removal is off for the whole video, or ""."""
    if rules is None:
        return "profile_unresolved"
    from services.embedded_extractor import filter_streams_safe_to_remove

    unwanted = _unwanted(streams, rules)
    candidates = [
        t
        for t in tracks
        if t.stream_index in unwanted
        and t.fmt is not None
        and t.sidecar
        and t.action != ACTION_SKIP
    ]
    for track in tracks:
        # A track of an unwanted language without a sidecar of its own stays.
        if track.stream_index in unwanted and track not in candidates and not track.reason:
            track.reason = "no_sidecar_for_track"
    safe = filter_streams_safe_to_remove(
        [{"stream_index": t.stream_index, "language": t.raw_language} for t in tracks],
        [(t.stream_index, t.sub_index) for t in candidates],
        rules.keep_langs,
    )
    allowed = {idx for idx, _ in safe}
    removable = [t for t in candidates if t.stream_index in allowed]
    if removable and len(removable) >= len(tracks):
        for track in removable:
            track.reason = "last_subtitle_track"
        return "last_subtitle_track"
    for track in removable:
        track.remove = True
        track.reason = "unwanted_language;" + (
            "extract_first" if track.extract else "sidecar_exists"
        )
    return ""


def plan_streams(
    video: str, streams: list[dict], rules: KeepRules | None, *, remove_cap_gb: float = 0
) -> VideoPlan:
    """The plan for one probed video. Pure apart from looking for sidecars on disk."""
    plan = VideoPlan(video=video, keep_langs=set(rules.keep_langs) if rules else None)
    plan.tracks = _tracks_of(streams)
    _plan_extraction(video, plan.tracks)
    plan.remove_blocked = _plan_removal(plan.tracks, streams, rules)
    if not plan.remove_blocked and remove_cap_gb:
        try:
            too_large = os.path.getsize(video) > remove_cap_gb * 1024**3
        except OSError:
            too_large = False
        if too_large:
            plan.remove_blocked = "file_too_large"
            for track in plan.tracks:
                if track.remove:
                    track.remove, track.reason = False, "file_too_large"
    for track in plan.tracks:
        track.finalize()
    return plan


def _probe(video: str, *, use_cache: bool = True) -> dict:
    from remux import get_media_streams

    return get_media_streams(video, use_cache=use_cache)


def resolve_rules(item: dict) -> KeepRules | None:
    """The keep rules for ``item``, or None when they cannot be known now (never strip blind)."""
    from config import get_settings
    from services.foreign_track_cleanup import (
        _get_title_override,
        _OverrideUnavailableError,
        cleanup_keep_languages,
        keep_tags_for,
        settings_ids,
    )
    from services.foreign_tracks.policy import resolve_policy

    try:
        # A title whose own cleanup switch says "off" is not stripped by anything.
        if _get_title_override(item) is False:
            return None
    except _OverrideUnavailableError:
        return None
    keep = cleanup_keep_languages(item)
    if not keep:
        return None
    series_id, movie_id = settings_ids(item)
    policy = resolve_policy(
        series_id=series_id, movie_id=movie_id, instance_name=item.get("instance_name") or None
    )
    if policy is None:
        return None
    base_codes, tags = keep_tags_for(item, keep)
    keep_und = bool(getattr(get_settings(), "cleanup_foreign_tracks_keep_und", False))
    return KeepRules(keep_langs=base_codes, keep_tags=tags, keep_und=keep_und, policy=policy)


def plan_video(item: dict, *, use_cache: bool = True) -> VideoPlan:
    """Probe ``item["file_path"]`` and plan it. A probe failure is reported, not raised."""
    from config import get_settings

    video = item["file_path"]
    if not os.path.isfile(video):
        return VideoPlan(video=video, error="file_missing")
    try:
        streams = _probe(video, use_cache=use_cache).get("streams", [])
    except Exception as exc:  # noqa: BLE001 — one unreadable file must not stop the sweep
        logger.warning("stream sweep: probe failed for %s: %s", video, exc)
        return VideoPlan(video=video, error="probe_failed")
    cap = float(getattr(get_settings(), "foreign_track_sweep_max_file_gb", 0) or 0)
    plan = plan_streams(video, streams, resolve_rules(item), remove_cap_gb=cap)
    if item.get("shared") and not plan.remove_blocked:
        plan.remove_blocked = "shared_between_instances"
    return plan


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


def _item_dict(video) -> dict:
    """The item dict the profile and keep-set resolution reads, for a library video."""
    return {
        "file_path": video.path,
        "item_type": "episode",
        "sonarr_series_id": video.series_id if video.kind == "sonarr" else None,
        "standalone_series_id": video.series_id if video.kind == "standalone" else None,
        "radarr_movie_id": None,
        "standalone_movie_id": None,
        "instance_name": video.instance,
        "target_language": None,
    }


def list_videos(scope: dict) -> list[dict]:
    """One item dict per episode video of ``scope``, sorted by path (a stable cursor order).

    ``scope``: ``{"type": "all"}``, ``{"type": "series", "series_id": int, "instance": str|None}``
    (a negative id is a standalone series) or ``{"type": "video", "path": str}`` (a file or a
    folder). The videos come from the library listing, not from wanted rows, so a series whose
    subtitles are all present is covered too. An instance narrows a series to that instance,
    because ids are only unique per instance.
    """
    from services.library_videos import iter_library_videos

    kind = scope.get("type", "all")
    if kind == "all":
        videos = iter_library_videos()
    elif kind == "video":
        videos = iter_library_videos(path=scope.get("path"))
    elif kind == "series":
        from services.instance_scope import scope_for

        series_id = int(scope["series_id"])
        standalone = series_id < 0
        # Ids are only unique per instance: the default instance is scope "" (None here).
        wanted_instance = (
            None if standalone else (scope_for("series", scope.get("instance")) or None)
        )
        videos = (
            v
            for v in iter_library_videos(series_id=abs(series_id))
            if v.kind == ("standalone" if standalone else "sonarr")
            and (standalone or v.instance == wanted_instance)
        )
    else:
        raise ValueError(f"unknown scope {kind!r}")
    items: dict[str, dict] = {}
    selected = list(videos)
    # Sharing is judged on the whole library: a series-scoped run must still see that
    # another series or instance lists the same file.
    owners: dict[str, set[tuple]] = {}
    if kind != "all":
        wanted_paths = {v.path for v in selected}
        for other in iter_library_videos():
            if other.path in wanted_paths:
                owners.setdefault(other.path, set()).add(
                    (other.kind, other.instance, other.series_id)
                )
    for video in selected:
        item = items.setdefault(video.path, _item_dict(video))
        owner = (video.kind, video.instance, video.series_id)
        if len(owners.get(video.path, ())) > 1:
            item["shared"] = True
        if item.setdefault("_owner", owner) != owner:
            # Two series or instances list the same file under their own, possibly
            # different keep rules: no removal on either one's say-so.
            item["shared"] = True
    for item in items.values():
        item.pop("_owner", None)
    return [items[path] for path in sorted(items)]


# ---------------------------------------------------------------------------
# Execute
# ---------------------------------------------------------------------------

_busy_lock = threading.Lock()
_busy: set[str] = set()


def _claim(video: str) -> bool:
    with _busy_lock:
        if video in _busy:
            return False
        _busy.add(video)
        return True


def _release(video: str) -> None:
    with _busy_lock:
        _busy.discard(video)


def is_being_written(video: str, now: float | None = None) -> bool:
    """Whether the file was touched more recently than ``foreign_track_min_file_age_s``."""
    from config import get_settings

    min_age = int(getattr(get_settings(), "foreign_track_min_file_age_s", 600) or 0)
    try:
        age = (now if now is not None else time.time()) - os.path.getmtime(video)
    except OSError:
        return True
    return age < min_age


def check_allowed(*, extract: bool, remove: bool) -> None:
    """Refuse an action whose setting is off. Raises ``SweepRefusedError``."""
    from config import get_settings

    settings = get_settings()
    if extract and not getattr(settings, "embedded_sweep_allow_extract", False):
        raise SweepRefusedError("extract_disabled", "embedded_sweep_allow_extract is off")
    if remove and not getattr(settings, "embedded_sweep_allow_remove", False):
        raise SweepRefusedError("remove_disabled", "embedded_sweep_allow_remove is off")


def _stream_info(track: TrackPlan) -> dict:
    return {
        "sub_index": track.sub_index,
        "stream_index": track.stream_index,
        "format": track.fmt,
        "language": track.raw_language,
        "kind": track.kind,
    }


def _track_dialogue(video: str, track: TrackPlan) -> tuple[list[float], frozenset[str]] | None:
    """Dialogue start times and spoken texts of the container track, from a throw-away extraction."""
    from ass_utils import extract_subtitle_stream
    from services.duplicate_dialogue_audit import spoken_lines
    from services.language_agreement_audit import _starts

    tmp_dir = tempfile.mkdtemp(prefix="sublarr-sweep-")
    try:
        out = os.path.join(tmp_dir, f"track.{track.fmt}")
        extract_subtitle_stream(video, _stream_info(track), out)
        return _starts(out), _texts(out, spoken_lines)
    except Exception as exc:  # noqa: BLE001 — unverifiable means "stays"
        logger.warning("stream sweep: cannot read track %s of %s: %s", track.sub_index, video, exc)
        return None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _texts(path: str, spoken_lines) -> frozenset[str]:
    try:
        with open(path, "rb") as fh:
            found = spoken_lines(fh.read())
    except OSError:
        return frozenset()
    return frozenset(text for _start, text in found[0]) if found else frozenset()


def verify_sidecar(video: str, track: TrackPlan) -> str | None:
    """None when the sidecar may stand in for the track, else why not.

    The name alone proves nothing (a file of another episode, another release or a
    translation can sit under it), so the sidecar must be that very track: about as
    many dialogue lines, not fewer and not more, and the lines at the track's own times.
    """
    from services.language_agreement_audit import _share, _starts

    if not track.sidecar or not os.path.isfile(track.sidecar):
        return "sidecar_missing"
    if os.path.getsize(track.sidecar) == 0:
        return "sidecar_empty"
    have = _starts(track.sidecar)
    if not have:
        return "sidecar_unreadable"
    from services.duplicate_dialogue_audit import spoken_lines

    measured = _track_dialogue(video, track)
    wanted = measured[0] if measured else None
    if not wanted:
        return "track_unmeasurable"
    if len(have) < MIN_DIALOGUE_SHARE * len(wanted):
        return f"sidecar_incomplete:{len(have)}/{len(wanted)}"
    if len(have) > MAX_DIALOGUE_SHARE * len(wanted):
        return f"sidecar_larger:{len(have)}/{len(wanted)}"
    share = _share(have, wanted)
    if share < MIN_TIMING_SHARE:
        return f"sidecar_differs:{share:.2f}"
    # Times alone are not the track: a translation or another edit that kept the times
    # would pass. The spoken text has to be the track's own.
    mine, theirs = _texts(track.sidecar, spoken_lines), measured[1]
    if not theirs:
        return "track_text_unmeasurable"
    if not mine:
        return "sidecar_text_missing"
    # Both ways: one repeated sentence at every time would cover itself, not the track.
    common = min(len(mine & theirs) / len(mine), len(mine & theirs) / len(theirs))
    if common < MIN_TEXT_SHARE:
        return f"sidecar_text_differs:{common:.2f}"
    return None


def _remove_streams(video: str, streams: list[tuple[int, int]]) -> str | None:
    """Remux the streams out with a backup in the trash dir. None: the remux was skipped."""
    from config import get_settings
    from remux import remove_subtitle_streams

    settings = get_settings()
    return remove_subtitle_streams(
        video_path=video,
        streams=streams,
        use_reflink=getattr(settings, "remux_use_reflink", True),
        trash_dir=getattr(settings, "remux_trash_dir", ".sublarr"),
    )


@dataclass
class VideoResult:
    video: str
    status: str = "ok"  # ok | skipped | failed | dry_run
    detail: str = ""
    extracted: int = 0
    removed: int = 0
    kept_unverified: int = 0
    plan: VideoPlan | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "plan"}


def _extract_tracks(item: dict, plan: VideoPlan) -> int:
    from config import get_settings
    from services.embedded_extractor import _finish_extracted_sidecar, extract_streams
    from services.media_ids import series_key_for_item

    wanted = [t for t in plan.tracks if t.extract]
    if not wanted:
        return 0
    _any, _remove, extracted = extract_streams(
        plan.video, [_stream_info(t) for t in wanted], log_label="stream-sweep"
    )
    targets = {t.sidecar: t for t in wanted}
    fresh = [e for e in extracted if e["output_path"] in targets]
    settings = get_settings()
    for entry in fresh:
        track = targets[entry["output_path"]]
        if plan.keep_langs is None or track.language not in plan.keep_langs:
            # Outside the profile: the extract pipeline would trash it as a non-target
            # sidecar and the next sweep would write it again.
            _vouch(plan.video, track)
        _finish_extracted_sidecar(
            entry["output_path"], settings, series_key_for_item(item), item.get("instance_name")
        )
    return len(fresh)


def _vouch(video: str, track: TrackPlan) -> bool:
    from services.foreign_tracks.sidecars import record_sweep_origin

    return record_sweep_origin(video, track.language)


def _layout(tracks: list[TrackPlan]) -> list[tuple]:
    return [(t.stream_index, t.sub_index, t.raw_language, t.codec) for t in tracks]


def _streams_unchanged(plan: VideoPlan) -> bool:
    """Whether the container still holds exactly the subtitle tracks the plan was made for.

    Verification extracts every candidate and takes its time; the foreign-track cleanup
    or a post-download remux may have rewritten the file meanwhile, and the planned
    indices would then name other tracks.
    """
    try:
        streams = _probe(plan.video, use_cache=False).get("streams", [])
    except Exception as exc:  # noqa: BLE001 — unknown layout: nothing is removed
        logger.warning("stream sweep: re-probe failed for %s: %s", plan.video, exc)
        return False
    return _layout(_tracks_of(streams)) == _layout(plan.tracks)


def _identity(video: str) -> tuple | None:
    """Size, modification time and inode: changes when the file was replaced or rewritten."""
    try:
        st = os.stat(video)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_ino)


def _inside_library(video: str) -> bool:
    """Whether ``video`` resolves inside the configured media path (symlinks resolved)."""
    from config import get_settings
    from services.embedded_extractor import validate_extract_target

    # An unset media path would let the shared check wave everything through; the sweep
    # rewrites containers, so it fails closed.
    if not getattr(get_settings(), "media_path", ""):
        return False
    return validate_extract_target(video) is None


def _remove_verified(plan: VideoPlan, result: VideoResult, identity: tuple | None = None) -> None:
    if plan.remove_blocked:
        result.detail = plan.remove_blocked
        return
    verified: list[tuple[int, int]] = []
    for track in plan.tracks:
        if not track.remove:
            continue
        problem = verify_sidecar(plan.video, track)
        if not problem and not _vouch(plan.video, track):
            # Without the origin row the extract pipeline would trash the only copy.
            problem = "origin_unrecorded"
        if problem:
            track.remove, track.reason = False, problem
            result.kept_unverified += 1
        else:
            verified.append((track.stream_index, track.sub_index))
    if not verified or len(verified) >= len(plan.tracks):
        return
    if not _streams_unchanged(plan) or (identity is not None and _identity(plan.video) != identity):
        # Another release (a Sonarr upgrade) can carry the same track layout: the sidecars
        # were verified against the old file, so the new one stays as it is.
        result.status, result.detail = "skipped", "streams_changed"
        return
    backup = _remove_streams(plan.video, verified)
    if backup is None:
        result.detail = "remux_skipped"
        return
    result.removed = len(verified)
    from services.action_log import record_action
    from services.action_log_undo import remux_bak_undo

    # Never raises: the file is already cleaned, the row is a record of it.
    record_action(
        "stream_swept",
        file_path=plan.video,
        params={"removed_subtitle_tracks": len(verified)},
        details={
            "removed": [
                {"index": t.stream_index, "language": t.language, "kind": t.kind}
                for t in plan.tracks
                if (t.stream_index, t.sub_index) in verified
            ]
        },
        **remux_bak_undo(backup),
    )


def apply_plan(
    item: dict, *, extract: bool, remove: bool, dry_run: bool = True, now: float | None = None
) -> VideoResult:
    """Do (or, with ``dry_run``, only plan) the sweep for one video.

    The plan is rebuilt from a fresh probe — never from what a preview showed earlier —
    and a non-dry run needs the matching setting switched on.
    """
    video = item["file_path"]
    if not dry_run:
        check_allowed(extract=extract, remove=remove)
    plan = plan_video(item, use_cache=dry_run)
    result = VideoResult(video=video, plan=plan)
    if plan.error:
        result.status, result.detail = "failed", plan.error
        return result
    if dry_run:
        result.status = "dry_run"
        return result
    if not _inside_library(video):
        result.status, result.detail = "failed", "outside_media_path"
        return result
    if is_being_written(video, now):
        result.status, result.detail = "skipped", "recently_modified"
        return result
    identity = _identity(video)
    if not _claim(video):
        result.status, result.detail = "skipped", "in_use"
        return result
    try:
        if extract:
            result.extracted = _extract_tracks(item, plan)
        if remove:
            # Re-plan: the sidecars an extraction just wrote exist now.
            plan = plan_video(item, use_cache=False)
            result.plan = plan
            _remove_verified(plan, result, identity)
    except Exception as exc:  # noqa: BLE001 — a video that fails must not stop the batch
        logger.warning("stream sweep: %s failed: %s", video, exc, exc_info=True)
        result.status, result.detail = "failed", str(exc)[:200]
    finally:
        _release(video)
    return result
