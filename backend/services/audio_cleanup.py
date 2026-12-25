"""Audio-track cleanup: take the tracks of languages nobody listens to out of a video.

A release often carries a dozen dubs. With ``audio_cleanup_keep_languages`` set (German,
English, Japanese, Chinese and Korean by default) every other track can go. The rules are
conservative, because a removed track is gone until the backup is restored:

* a track whose language is unknown (``und``, ``mul``, no tag) stays,
* a track flagged ``original`` stays (that is the language the show was made in),
* the last audio track stays: a video that has no track of a kept language is not touched,
* nothing is removed unless ``audio_cleanup_allow_remove`` is on, and a dry run never writes.

The run is a background job like the stream sweep: batched, throttled, resumable, one at a
time. The remux itself (backup, verification, atomic swap) is ``remux.remove_audio_streams``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from services import embedded_sweep as sweep

logger = logging.getLogger(__name__)

STATE_KEY = "audio_cleanup_state"
BATCH_SIZE = 10
THROTTLE_S = 2.0
RECENT = 20
#: Language tags that say nothing about the language.
_UNKNOWN = frozenset({"", "und", "mul", "mis", "zxx"})

ACTION_KEEP = "keep"
ACTION_REMOVE = "remove"


class AudioCleanupRefusedError(Exception):
    """A real run asked for while ``audio_cleanup_allow_remove`` is off."""

    code = "remove_disabled"


@dataclass
class AudioTrack:
    stream_index: int
    language: str
    raw_language: str
    codec: str
    channels: int
    title: str
    action: str = ACTION_KEEP
    reason: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class AudioPlan:
    video: str
    tracks: list[AudioTrack] = field(default_factory=list)
    error: str = ""
    blocked: str = ""

    @property
    def removals(self) -> list[AudioTrack]:
        return [t for t in self.tracks if t.action == ACTION_REMOVE]

    def as_dict(self) -> dict:
        return {
            "video": self.video,
            "error": self.error,
            "blocked": self.blocked,
            "tracks": [t.as_dict() for t in self.tracks],
        }


def keep_languages() -> frozenset[str]:
    """The normalised language codes of ``audio_cleanup_keep_languages``."""
    from config import get_settings
    from config_language_data import normalize_language_code

    raw = getattr(get_settings(), "audio_cleanup_keep_languages", None) or []
    return frozenset(
        (normalize_language_code(str(code).strip().lower()) or str(code).strip().lower())
        for code in raw
        if str(code).strip()
    )


def plan_streams(video: str, streams: list[dict], keep: frozenset[str]) -> AudioPlan:
    """The plan for one video from its probed streams. Pure."""
    plan = AudioPlan(video=video)
    for stream in streams:
        if stream.get("codec_type") != "audio":
            continue
        language, raw = sweep._language(stream)
        tags = stream.get("tags") or {}
        track = AudioTrack(
            stream_index=int(stream.get("index", -1)),
            language=language,
            raw_language=raw,
            codec=str(stream.get("codec_name") or ""),
            channels=int(stream.get("channels") or 0),
            title=str(tags.get("title") or ""),
        )
        original = bool((stream.get("disposition") or {}).get("original"))
        if raw in _UNKNOWN or language in _UNKNOWN:
            track.reason = "unknown_language"
        elif original:
            track.reason = "original"
        elif language in keep:
            track.reason = "kept_language"
        else:
            track.action, track.reason = ACTION_REMOVE, "language_not_kept"
        plan.tracks.append(track)
    if not keep:
        plan.blocked = "no_keep_languages"
    elif not plan.tracks:
        plan.blocked = "no_audio"
    elif len(plan.removals) == len(plan.tracks):
        # Nothing of a kept language: the video is not what the setting was written for.
        plan.blocked = "no_track_of_a_kept_language"
    if plan.blocked:
        for track in plan.tracks:
            if track.action == ACTION_REMOVE:
                track.action, track.reason = ACTION_KEEP, plan.blocked
    return plan


def plan_video(item: dict, *, use_cache: bool = True) -> AudioPlan:
    video = item["file_path"]
    try:
        streams = sweep._probe(video, use_cache=use_cache).get("streams", [])
    except Exception as exc:  # noqa: BLE001 — an unreadable file is reported, not removed from
        return AudioPlan(video=video, error=str(exc)[:200])
    return plan_streams(video, streams, keep_languages())


def check_allowed() -> None:
    from config import get_settings

    if not getattr(get_settings(), "audio_cleanup_allow_remove", False):
        raise AudioCleanupRefusedError("audio_cleanup_allow_remove is off")


@dataclass
class VideoResult:
    video: str
    status: str = "ok"  # ok | skipped | failed | dry_run
    detail: str = ""
    removed: int = 0
    plan: AudioPlan | None = None


def _layout(plan: AudioPlan) -> list[tuple]:
    return [(t.stream_index, t.language, t.codec) for t in plan.tracks]


def apply_plan(item: dict, *, dry_run: bool = True, now: float | None = None) -> VideoResult:
    """Do (or, with ``dry_run``, only plan) the cleanup for one video from a fresh probe."""
    video = item["file_path"]
    identity = None
    if not dry_run:
        check_allowed()
        # The second probe must still refer to the release seen by the first.
        identity = sweep._identity(video)
        if identity is None:
            return VideoResult(video=video, status="failed", detail="identity_unavailable")
    plan = plan_video(item, use_cache=dry_run)
    result = VideoResult(video=video, plan=plan)
    if plan.error:
        result.status, result.detail = "failed", plan.error
        return result
    if dry_run:
        result.status = "dry_run"
        return result
    if not plan.removals:
        result.detail = plan.blocked
        return result
    if not sweep._inside_library(video):
        result.status, result.detail = "failed", "outside_media_path"
        return result
    if sweep.is_being_written(video, now):
        result.status, result.detail = "skipped", "recently_modified"
        return result
    if not sweep._claim(video):
        result.status, result.detail = "skipped", "in_use"
        return result
    try:
        if identity is None or sweep._identity(video) != identity:
            result.status, result.detail = "skipped", "streams_changed"
            return result
        again = plan_video(item, use_cache=False)
        if again.error or _layout(again) != _layout(plan) or identity != sweep._identity(video):
            result.status, result.detail = "skipped", "streams_changed"
            return result
        from config import get_settings
        from remux import remove_audio_streams

        settings = get_settings()
        backup = remove_audio_streams(
            video,
            [t.stream_index for t in again.removals],
            expected_identity=identity,
            use_reflink=getattr(settings, "remux_use_reflink", True),
            trash_dir=getattr(settings, "remux_trash_dir", ".sublarr"),
        )
        if backup is None:
            result.detail = "remux_skipped"
        else:
            result.removed = len(again.removals)
            logger.info(
                "audio cleanup: %s: removed %s, backup %s",
                video,
                [(t.stream_index, t.language) for t in again.removals],
                backup,
            )
            _record_activity(video, again.removals, backup)
    except Exception as exc:  # noqa: BLE001 — a video that fails must not stop the batch
        logger.warning("audio cleanup: %s failed: %s", video, exc, exc_info=True)
        result.status, result.detail = "failed", str(exc)[:200]
    finally:
        sweep._release(video)
    return result


def _record_activity(video: str, removals, backup: str | None = None) -> None:
    """One action-log row per cleaned video, with the container backup as undo."""
    from services.action_log import record_action
    from services.action_log_undo import remux_bak_undo

    # Never raises: the file is already cleaned, the row is a record of it.
    record_action(
        "audio_cleaned",
        file_path=video,
        params={"count": len(removals)},
        details={
            "removed": [{"index": t.stream_index, "language": t.language} for t in removals],
        },
        **remux_bak_undo(backup),
    )


# --- the job ---------------------------------------------------------------------------------

_lock = threading.Lock()


@dataclass
class JobState:
    running: bool = False
    dry_run: bool = True
    scope: dict = field(default_factory=dict)
    total: int = 0
    done: int = 0
    remaining: int = 0
    #: Tracks by action over the videos done so far (the dry run's result).
    planned: dict = field(default_factory=lambda: {ACTION_KEEP: 0, ACTION_REMOVE: 0})
    removed: int = 0
    skipped: int = 0
    failed: int = 0
    cancel_requested: bool = False
    cursor: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    last_file: str = ""
    error: str = ""
    recent: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


_state = JobState()


def get_state() -> dict:
    return _state.as_dict()


def cancel() -> bool:
    if not _state.running:
        return False
    _state.cancel_requested = True
    return True


def _saved_cursor(scope: dict) -> str:
    from db.repositories.config import ConfigRepository

    raw = ConfigRepository().get_config_entry(STATE_KEY)
    if not raw:
        return ""
    try:
        saved = json.loads(raw)
    except ValueError:
        return ""
    same = saved.get("scope") == scope and saved.get("keep") == sorted(keep_languages())
    return saved.get("cursor", "") if same and not saved.get("finished") else ""


def _save_cursor(*, finished: bool) -> None:
    from db.repositories.config import ConfigRepository

    payload = {
        "scope": _state.scope,
        "keep": sorted(keep_languages()),
        "cursor": _state.cursor,
        "finished": finished,
    }
    ConfigRepository().save_config_entry(STATE_KEY, json.dumps(payload))


def start(
    app,
    items: list[dict],
    *,
    scope: dict,
    dry_run: bool = True,
    limit: int | None = None,
    resume: bool = False,
    throttle_s: float | None = None,
) -> bool:
    """Start a run over ``items``. False when one is already running.

    Raises ``AudioCleanupRefusedError`` for a real run while the setting is off.
    """
    global _state

    if not dry_run:
        check_allowed()
    if resume:
        cursor = _saved_cursor(scope)
        if cursor:
            items = [i for i in items if i["file_path"] > cursor] or items
    in_scope = len(items)
    if limit:
        items = items[:limit]
    pause = THROTTLE_S if throttle_s is None else throttle_s
    with _lock:
        if _state.running:
            return False
        _state = JobState(
            running=True,
            dry_run=dry_run,
            scope=scope,
            total=len(items),
            remaining=in_scope - len(items),
            started_at=datetime.now(UTC).isoformat(),
        )

    def _run():
        with app.app_context():
            try:
                _execute(items, pause, in_scope)
            except Exception as exc:  # noqa: BLE001 — a crash must not leave it "running"
                logger.exception("audio cleanup failed: %s", exc)
                _state.error = str(exc)[:200]
            finally:
                _state.running = False
                _state.finished_at = datetime.now(UTC).isoformat()

    from services.background_tasks import submit_background

    try:
        submit_background(_run)
    except Exception:
        _state.running = False
        raise
    return True


def _record(result: VideoResult) -> None:
    _state.done += 1
    _state.removed += result.removed
    if result.status == "skipped":
        _state.skipped += 1
    elif result.status == "failed":
        _state.failed += 1
    _state.last_file = result.video
    entry = {"file": result.video, "status": result.status, "detail": result.detail}
    if result.plan is not None:
        for track in result.plan.tracks:
            _state.planned[track.action] = _state.planned.get(track.action, 0) + 1
        if _state.dry_run or result.removed:
            entry["tracks"] = [t.as_dict() for t in result.plan.tracks]
    _state.recent.insert(0, entry)
    del _state.recent[RECENT:]


def _execute(items: list[dict], pause: float, in_scope: int | None = None) -> None:
    in_scope = len(items) if in_scope is None else in_scope
    cancelled = False
    for start in range(0, len(items), BATCH_SIZE):
        for item in items[start : start + BATCH_SIZE]:
            if _state.cancel_requested:
                cancelled = True
                break
            result = apply_plan(item, dry_run=_state.dry_run)
            _record(result)
            _state.cursor = item["file_path"]
            # Only a remux loads the disks; a video that planned to nothing costs a probe.
            if pause and result.removed:
                time.sleep(pause)
        if cancelled:
            _state.remaining = in_scope - _state.done
            break
        if not _state.dry_run:
            _save_cursor(finished=False)
    if not _state.dry_run and _state.cursor:
        _save_cursor(finished=_state.remaining <= 0)
