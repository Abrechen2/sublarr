"""Remux engine — safely removes subtitle streams from video containers.

Workflow:
  1. Probe container to confirm stream exists.
  2. Select backend: mkvmerge (MKV) or ffmpeg (MP4/other).
  3. Remux to a temp file in the same directory.
  4. Verify temp file (duration ±2 s, stream counts, size ≥ 50 %).
  5. Atomic swap: original kept in the trash, temp renamed over the original.
  6. The kept original is a hardlink where possible, else a CoW reflink
     (Btrfs/XFS), else a copy.

License: GPL-3.0
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.foreign_tracks.select import TrackPolicy

logger = logging.getLogger(__name__)


class RemuxError(Exception):
    """Raised when any remux step fails."""


class RemuxVerificationError(RemuxError):
    """The remuxed file did not match the original — the same input fails the
    same way every time, so retrying only repeats the remux. The original is
    untouched; a human should look at the file.
    """


# ---------------------------------------------------------------------------
# CoW / reflink helper
# ---------------------------------------------------------------------------


def _try_reflink(src: str, dst: str) -> bool:
    """Attempt `cp --reflink=always -- src dst`. Returns True on success.

    ``always``, not ``auto``: ``auto`` falls back to a full copy inside cp, so
    on a filesystem without CoW (Unraid's shfs) this was a plain copy under a
    120 s timeout — killed half-way for any large video, then repeated by
    ``shutil.copy2``, and logged as a reflink when it did finish. ``always``
    fails at once where there is no CoW and leaves the copy to the caller.

    Audit Gemini-2026-05-09 R1: ``--`` separates cp's flags from positional
    arguments. Without it, a leading ``-`` in src/dst (rare on a server
    but possible with attacker-controlled basenames) would let cp
    interpret them as flags. Same defence as ``_safe_arg_path`` provides
    for ffmpeg/mkvmerge — applied here for parity.
    """
    try:
        result = subprocess.run(
            ["cp", "--reflink=always", "--", src, dst],
            capture_output=True,
            timeout=120,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


# Forbidden absolute roots for ``trash_dir`` setting. A user-controlled path
# in this list (or below it) would put recovery copies of subtitle/video data
# in privileged areas of the container. Mirrors the standalone-folder
# blocklist (audit S0-2) and applies to BOTH absolute and relative
# trash_dir configurations once they are resolved against media_path.
_FORBIDDEN_TRASH_ROOTS = (
    "/",
    "/etc",
    "/proc",
    "/sys",
    "/dev",
    "/run",
    "/boot",
    "/root",
    "/var/log",
    "/var/run",
    "/var/lib",
    "/usr",
    "/lib",
    "/lib64",
    "/sbin",
    "/bin",
)


def _is_forbidden_trash_root(path: str) -> bool:
    """Return True when ``path`` is exactly a forbidden system root or a
    direct descendant. Cross-platform — normalises Windows separators."""
    norm = os.path.normpath(path).replace("\\", "/").rstrip("/") or "/"
    for root in _FORBIDDEN_TRASH_ROOTS:
        if norm == root:
            return True
        if root != "/" and norm.startswith(root + "/"):
            return True
    return False


def _resolve_trash_dir(video_path: str, trash_dir_setting: str) -> str:
    """Return the absolute path to the trash directory for this video.

    Audit G3: an absolute ``trash_dir_setting`` used to be returned
    unchecked, letting a config like ``remux_trash_dir=/etc/sublarr``
    seed backups in privileged paths. The resolver now refuses absolute
    paths that fall on / inside ``_FORBIDDEN_TRASH_ROOTS`` and silently
    falls back to the standard ``.sublarr`` under ``media_path`` for
    those cases.

    Audit Gemini-2026-05-09 R2: relative settings used to be
    ``os.path.join(media_root, setting)``-ed and returned unchecked. A
    setting of ``../../../etc`` would then escape ``media_root``. We now
    resolve the joined path and verify it stays inside ``media_root`` via
    ``is_safe_path``; a traversal attempt falls back to ``.sublarr`` like
    the absolute-forbidden-root case.
    """
    if os.path.isabs(trash_dir_setting):
        if _is_forbidden_trash_root(trash_dir_setting):
            logger.warning(
                "remux_trash_dir=%s lands on a forbidden system root; falling back to "
                "<media_path>/.sublarr",
                trash_dir_setting,
            )
            trash_dir_setting = ".sublarr"
        else:
            return trash_dir_setting

    # Find longest watched-folder prefix
    try:
        from config import get_settings

        settings = get_settings()
        media_root = getattr(settings, "media_path", "") or os.path.dirname(video_path)
    except Exception:
        media_root = os.path.dirname(video_path)

    candidate = os.path.normpath(os.path.join(media_root, trash_dir_setting))
    try:
        from security_utils import is_safe_path

        # is_safe_path(file_path, base_dir) — argument order matters:
        # we want to verify ``candidate`` (the path) stays inside
        # ``media_root`` (the base). A reversed call would silently
        # let traversal slip through.
        if media_root and not is_safe_path(candidate, media_root):
            logger.warning(
                "remux_trash_dir=%s escapes media_path (%s); falling back to <media_path>/.sublarr",
                trash_dir_setting,
                media_root,
            )
            return os.path.normpath(os.path.join(media_root, ".sublarr"))
    except Exception:
        # security_utils unavailable in unit-test harness — fall through
        pass
    return candidate


def _reserve_backup_path(dest_dir: str, basename: str, timestamp: int) -> str:
    """Claim an unused backup filename in ``dest_dir`` and return it.

    The name is claimed by creating the file with ``O_EXCL``, so the check and
    the claim are one operation. Asking ``os.path.exists`` first and copying
    afterwards is not: two remux threads backing up same-named episodes from
    different season folders both saw a free path and copied onto it, leaving
    one original without a backup (sandbox VM, 1.14.4-rc.8 — 27 of 30
    synchronized pairs collided). ``routes/remux.py`` runs two real workers,
    and ``_jobs_lock`` guards the job status, not this helper.

    The caller then copies over the reserved placeholder, which is safe
    precisely because the name now belongs to it.
    """
    import uuid as _uuid

    candidate = os.path.join(dest_dir, f"{basename}.{timestamp}.bak")
    while True:
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            candidate = os.path.join(
                dest_dir, f"{basename}.{timestamp}.{_uuid.uuid4().hex[:8]}.bak"
            )
            continue
        os.close(fd)
        return candidate


def _link_backup(video_path: str, dest_dir: str, basename: str, timestamp: int) -> str | None:
    """Hardlink ``video_path`` into ``dest_dir``; return the link, or None.

    ``os.link`` refuses an existing name, so the link itself claims the name
    the way ``_reserve_backup_path`` does with ``O_EXCL``. None means the
    filesystem would not link (another device, no hardlink support, a
    permission rule) and the caller has to copy.

    For a symlinked video the file behind it is linked: a hardlink of the symlink
    would be no backup, and a relative target breaks inside the trash folder.
    """
    import uuid as _uuid

    source = os.path.realpath(video_path)
    candidate = os.path.join(dest_dir, f"{basename}.{timestamp}.bak")
    while True:
        try:
            os.link(source, candidate)
        except FileExistsError:
            candidate = os.path.join(
                dest_dir, f"{basename}.{timestamp}.{_uuid.uuid4().hex[:8]}.bak"
            )
            continue
        except OSError as exc:
            logger.debug("Remux: cannot hardlink %s into trash (%s) — copying", video_path, exc)
            return None
        return candidate


def _record_backup_origin(bak_path: str, video_path: str) -> None:
    """Write the origin record; a failure leaves a backup without a restore target."""
    from remux.backup_cleanup import write_origin

    try:
        write_origin(bak_path, video_path)
    except OSError as exc:
        logger.warning(
            "Remux: could not record the origin of %s (%s) — it cannot be restored from the UI",
            bak_path,
            exc,
        )


def _make_backup(video_path: str, use_reflink: bool, trash_dir: str = "") -> str:
    """Keep the original in the trash directory and return the backup path.

    Layout: <trash_dir>/trash/<YYYY-MM-DD>/<basename>.<timestamp>.bak

    The backup is a hardlink where the filesystem allows one: instant, no
    I/O, no extra space while the original is still in the library. That is
    only a backup because every caller swaps the new file in by rename
    (``os.replace``), leaving the original inode untouched — never write into
    ``video_path`` in place after calling this. Before, every backup was a
    full copy: 26 minutes for one two-hour film on Unraid, enough to push a
    subtitle_automation tick past its abandon limit (prod 2026-10-02).
    Where linking fails the backup falls back to a reflink, then a copy.

    Audit G7: we used to fall back to a sibling ``video_path + ".bak"``
    when the trash dir could not be created. That hid a configuration
    problem (read-only trash) AND created a "recovery copy next to the
    original" UX surprise. Failure now raises ``RemuxError`` so the
    caller treats it as a real backup failure and aborts the destructive
    swap.
    """
    import time as _time

    basename = os.path.basename(video_path)
    date_str = __import__("datetime").date.today().isoformat()
    timestamp = int(_time.time())

    resolved = _resolve_trash_dir(video_path, trash_dir or ".sublarr")
    dest_dir = os.path.join(resolved, "trash", date_str)

    try:
        os.makedirs(dest_dir, exist_ok=True)
        linked = _link_backup(video_path, dest_dir, basename, timestamp)
        if linked:
            logger.info("Remux: hardlink backup in trash: %s", linked)
            _record_backup_origin(linked, video_path)
            return linked
        # The trash is flat and the name carries whole seconds only, so two
        # episodes of the same name from different season folders compete for
        # one path. Reserve it atomically before writing anything into it.
        bak_path = _reserve_backup_path(dest_dir, basename, timestamp)
        try:
            if use_reflink and _try_reflink(video_path, bak_path):
                # cp without -p leaves the reservation's own 0600 in place, while
                # copy2 below carries the source mode over by itself.
                shutil.copystat(video_path, bak_path)
                logger.info("Remux: reflink backup in trash: %s", bak_path)
            else:
                shutil.copy2(video_path, bak_path)
                logger.info("Remux: backup copied to trash: %s", bak_path)
        except OSError:
            # Only this call's exclusive reservation is disposable. A partial
            # copy must not consume the last space on a separate trash mount.
            with contextlib_suppress(OSError):
                os.unlink(bak_path)
            raise
        _record_backup_origin(bak_path, video_path)
        return bak_path
    except OSError as exc:
        raise RemuxError(f"could not create backup in trash dir {dest_dir}: {exc}") from exc


def _inherit_file_mode(source_path: str, target_path: str) -> None:
    """Copy ``source_path``'s permission bits onto ``target_path``.

    ``tempfile.mkstemp`` always creates its file 0600 regardless of umask, so a
    remuxed video swapped into place from one silently drops the original's
    permissions. The media server then fails to open the file with
    ``Permission denied`` while the library entry still looks perfectly healthy
    — the failure only surfaces at playback. Mirrors
    ``utils.atomic_write._make_world_readable``, which solves the same problem
    for subtitle sidecars.

    Call this *before* ``os.replace``, while the original is still in place.
    Falls back to 0644 minus the current umask when it can no longer be
    stat'd. Ownership is deliberately left alone: the remux runs unprivileged,
    so ``chown`` back to the original owner would fail anyway.
    """
    try:
        mode = stat.S_IMODE(os.stat(source_path).st_mode)
    except OSError:
        current_umask = os.umask(0o022)
        os.umask(current_umask)
        mode = 0o644 & ~current_umask
    with contextlib_suppress(OSError):
        os.chmod(target_path, mode)


# A remux writes its output next to the episode, so the work-in-progress file
# lands in the user's library rather than /tmp. The prefix makes it hidden (it
# no longer shows up in the library or in a media-server scan) and unmistakably
# ours, which is what lets _sweep_orphaned_temps delete by pattern safely.
REMUX_TEMP_PREFIX = ".sublarr-remux-"

# Only reclaim temps older than this. A remux finishes in minutes, so anything
# this stale belongs to a process that is gone. The margin matters because a
# second worker may legitimately be remuxing another file in the same directory
# right now — its temp must not be swept out from under it.
_TMP_MAX_AGE_SECONDS = 6 * 60 * 60


def _new_remux_temp(video_dir: str, suffix: str) -> tuple[int, str]:
    """Create the temp file a remux writes into, next to the original."""
    return tempfile.mkstemp(suffix=suffix, prefix=REMUX_TEMP_PREFIX, dir=video_dir)


def _sweep_orphaned_temps(video_dir: str) -> int:
    """Delete stale remux temps left in ``video_dir``; return how many went.

    The ``except`` branch around a remux unlinks its own temp, but a process
    that is killed outright — a container recreate mid-remux, an OOM kill —
    never reaches it, and a multi-gigabyte file stays behind next to the
    episode forever. Nothing else ever collects them: 13 orphans totalling
    23 GB were found in one library before this existed.

    Sweeping here, just before a new remux in the same directory, keeps it
    cheap and safe: no library-wide walk, and only files carrying our own
    prefix are ever considered. Failures are logged and ignored — a temp we
    cannot delete must not abort the remux the user actually asked for.
    """
    removed = 0
    try:
        entries = os.listdir(video_dir)
    except OSError:
        return 0

    cutoff = _time_now() - _TMP_MAX_AGE_SECONDS
    for name in entries:
        if not name.startswith(REMUX_TEMP_PREFIX):
            continue
        path = os.path.join(video_dir, name)
        try:
            if not os.path.isfile(path) or os.path.getmtime(path) > cutoff:
                continue
            size = os.path.getsize(path)
            os.unlink(path)
        except OSError as exc:
            logger.warning("Remux: could not remove orphaned temp %s: %s", path, exc)
            continue
        removed += 1
        logger.info("Remux: removed orphaned temp %s (%.1f MB)", path, size / 1024 / 1024)
    return removed


def _time_now() -> float:
    """Wall clock as a float — indirection so tests can age files deterministically."""
    import time as _time

    return _time.time()


# ---------------------------------------------------------------------------
# Backend selection
# ---------------------------------------------------------------------------


def _detect_backend(video_path: str) -> str:
    """Return 'mkvmerge' for MKV files, 'ffmpeg' otherwise."""
    ext = os.path.splitext(video_path)[1].lower()
    if ext in (".mkv", ".mka", ".mk3d"):
        return "mkvmerge"
    return "ffmpeg"


def _which(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def _safe_arg_path(path: str) -> str:
    """Argv-injection defence (Audit G8). Thin wrapper over the canonical
    ``security_utils.safe_subprocess_arg`` so every subprocess call site shares
    one implementation.
    """
    from security_utils import safe_subprocess_arg

    return safe_subprocess_arg(path)


# ---------------------------------------------------------------------------
# mkvmerge backend
# ---------------------------------------------------------------------------


@contextmanager
def _media_slot(label: str):
    """Run the remux subprocess inside the process-wide media IO gate.

    A gate that stays full for the whole wait surfaces as ``RemuxError`` so
    every caller's existing "remux failed, file untouched" path handles it.
    """
    from services.media_io_gate import MediaGateBusyError, media_io_gate

    try:
        with media_io_gate.slot(label):
            yield
    except MediaGateBusyError as exc:
        raise RemuxError(str(exc)) from None


def _remux_mkvmerge(
    video_path: str, stream_indices: list[int], output_path: str, kind: str = "subtitle"
) -> None:
    """Remove subtitle (or, with ``kind="audio"``, audio) streams using mkvmerge.

    `stream_indices` are the global track IDs as reported by ffprobe/mkvmerge -i
    (matches mkvmerge's --subtitle-tracks !N,M,... flag where the leading `!`
    applies to the whole comma-separated list, not to each element).
    """
    exclusions = "!" + ",".join(str(idx) for idx in stream_indices)
    # Audit G8: prepend "./" to filenames that begin with "-" so mkvmerge
    # parses them as positional paths instead of flags. mkvmerge does not
    # accept the "--" end-of-options marker for the input file.
    safe_video = _safe_arg_path(video_path)
    safe_output = _safe_arg_path(output_path)
    cmd = [
        "mkvmerge",
        "-o",
        safe_output,
        "--audio-tracks" if kind == "audio" else "--subtitle-tracks",
        exclusions,
        safe_video,
    ]
    logger.debug("Remux mkvmerge: %s", " ".join(cmd))
    from utils.io_timeout import compute_io_timeout

    with _media_slot("mkvmerge remux"):
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=compute_io_timeout(video_path),
        )
    if result.returncode not in (0, 1):  # mkvmerge exit 1 = warnings, still OK
        # mkvmerge writes hard errors to stdout, not stderr — include both so
        # failures are never logged with an empty reason.
        detail = (result.stderr or result.stdout or "").strip()[:500]
        raise RemuxError(f"mkvmerge failed (exit {result.returncode}): {detail}")


# ---------------------------------------------------------------------------
# ffmpeg backend
# ---------------------------------------------------------------------------


def _remux_ffmpeg(
    video_path: str, stream_indices: list[int], output_path: str, kind: str = "subtitle"
) -> None:
    """Remove subtitle or audio streams (by global index) using ffmpeg stream copy."""
    if not _which("ffmpeg"):
        raise RemuxError("ffmpeg not found")

    # Audit G8: ./-prefix paths whose basename begins with "-" so ffmpeg
    # cannot parse them as flags. ffmpeg has no end-of-options marker
    # before -i — relying on argv ordering alone is unsafe with attacker-
    # controlled filenames.
    safe_video = _safe_arg_path(video_path)
    safe_output = _safe_arg_path(output_path)
    cmd = ["ffmpeg", "-y", "-i", safe_video, "-map", "0"]
    for idx in stream_indices:
        cmd += ["-map", f"-0:{idx}"]
    cmd += ["-c", "copy", safe_output]

    logger.debug("Remux ffmpeg: %s", " ".join(cmd))
    from utils.io_timeout import compute_io_timeout

    with _media_slot("ffmpeg remux"):
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=compute_io_timeout(video_path),
        )
    if result.returncode != 0:
        raise RemuxError(f"ffmpeg failed (exit {result.returncode}): {result.stderr[-500:]}")


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def _probe(path: str) -> dict:
    """Run ffprobe and return parsed JSON."""
    if not _which("ffprobe"):
        raise RemuxError("ffprobe not found")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        _safe_arg_path(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RemuxError(f"ffprobe failed: {result.stderr[:300]}")
    import json

    return json.loads(result.stdout)


def _video_duration(info: dict) -> float:
    """Real video duration in seconds for an ffprobe ``info`` dict.

    Prefers the first video stream's own duration over the container's
    ``format.duration``. A container duration can be inflated by a phantom
    trailing segment — e.g. a subtitle track whose last event extends tens of
    seconds past the actual video — so a subtitle-only remux legitimately
    shrinks ``format.duration`` to the real video end. Comparing those container
    values then false-positives the duration guard even though no video/audio
    content was lost (observed on Solo Leveling S01E12: container 1478 s vs real
    video 1420 s).

    Matroska stores per-track length in a ``DURATION`` tag
    (``HH:MM:SS.fffffffff``); ffprobe surfaces it under ``stream.tags.DURATION``.
    Preference order: numeric stream ``duration`` → ``tags.DURATION`` → container
    ``format.duration``. Returns 0.0 when nothing usable is present.
    """
    for s in info.get("streams", []):
        if s.get("codec_type") != "video":
            continue
        d = s.get("duration")
        if d not in (None, "", "N/A"):
            try:
                return float(d)
            except (TypeError, ValueError):
                pass
        tags = s.get("tags") or {}
        # MakeMKV/mkvmerge suffix the tag with the track language
        # ("DURATION-eng"); missing it left the length unknown (prod 2026-11).
        tag = next(
            (v for k, v in tags.items() if k.upper().split("-", 1)[0] == "DURATION" and v),
            None,
        )
        if tag:
            try:
                h, m, sec = str(tag).split(":")
                return int(h) * 3600 + int(m) * 60 + float(sec)
            except (ValueError, AttributeError):
                pass
        break  # only the first video stream matters
    try:
        return float(info.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def _has_stream_duration(info: dict) -> bool:
    """Whether the first video stream reports its own length (a number or a DURATION tag)."""
    for s in info.get("streams", []):
        if s.get("codec_type") != "video":
            continue
        if s.get("duration") not in (None, "", "N/A"):
            return True
        tags = s.get("tags") or {}
        return any(k.upper().split("-", 1)[0] == "DURATION" and v for k, v in tags.items())
    return False


def _verify(
    original_path: str, remuxed_path: str, n_removed: int = 1, kind: str = "subtitle"
) -> None:
    """Compare duration, stream count, and file size between original and remux.

    Args:
        n_removed: How many streams of ``kind`` were intended to be removed.
        kind: ``"subtitle"`` (audio must stay) or ``"audio"`` (subtitles must stay and at
            least one audio stream must remain).
    """
    orig_info = _probe(original_path)
    new_info = _probe(remuxed_path)

    # Duration check: allow ±5 s or 1 % of total duration (whichever is larger).
    # Compare the VIDEO STREAM duration (via _video_duration), not the container
    # format.duration: some MKVs have a phantom trailing segment (e.g. a sub
    # track extending past the video) that inflates format.duration, so a
    # subtitle-only remux rewrites the segment length to the real video end and
    # a container-vs-container comparison false-positives. A strict 2 s cap
    # produces false-positive failures for long files (24-min anime = ~1 % ≈ 14 s).
    orig_dur = _video_duration(orig_info)
    new_dur = _video_duration(new_info)
    # A file without any per-stream duration (a WEB-DL muxed without DURATION tags) only
    # offers the container value, which a trailing subtitle or attachment segment inflates
    # (real file, 2026-12-05: 1524 s container, 1440 s of video, nothing lost). The duration
    # then proves little, so it gets a wide tolerance and the file size has to carry the check.
    exact = _has_stream_duration(orig_info) and _has_stream_duration(new_info)
    # Only a SHORTER result can be the phantom tail; a longer one is never explained by it.
    wide = not exact and new_dur < orig_dur
    # Removing audio never touches the video, so a phantom tail may be larger there (real file,
    # 2026-12-08: 1560 s container from subtitles, 1420 s of video and audio, nothing lost).
    wide_share = 0.15 if kind == "audio" else 0.08
    dur_tolerance = max(5.0, orig_dur * (wide_share if wide else 0.01))
    if orig_dur > 0 and abs(orig_dur - new_dur) > dur_tolerance:
        raise RemuxVerificationError(
            f"Duration mismatch: original={orig_dur:.1f}s remuxed={new_dur:.1f}s"
        )

    # Video + audio stream count must not decrease
    def _count(info: dict, codec_type: str) -> int:
        return sum(1 for s in info.get("streams", []) if s.get("codec_type") == codec_type)

    if _count(new_info, "video") < _count(orig_info, "video"):
        raise RemuxVerificationError("Video stream count decreased after remux")
    orig_audio = _count(orig_info, "audio")
    new_audio = _count(new_info, "audio")
    if kind == "audio":
        if orig_audio < n_removed:
            raise RemuxError(
                f"Audio streams already removed (orig={orig_audio}, wanted to remove {n_removed})"
                " — concurrent modification?"
            )
        if new_audio != orig_audio - n_removed or new_audio < 1:
            raise RemuxVerificationError(
                f"Unexpected audio stream count: expected {orig_audio - n_removed}, got {new_audio}"
            )
        if _count(new_info, "subtitle") < _count(orig_info, "subtitle"):
            raise RemuxVerificationError("Subtitle stream count decreased after audio remux")
    elif new_audio < orig_audio:
        raise RemuxVerificationError("Audio stream count decreased after remux")

    # Subtitle count should be exactly n_removed less.
    # If orig_subs < n_removed the container was already modified by a concurrent
    # worker — raise a clear error so the caller can log it as a harmless skip.
    orig_subs = _count(orig_info, "subtitle")
    new_subs = _count(new_info, "subtitle")
    if kind == "audio":
        n_removed = 0
    if orig_subs < n_removed:
        raise RemuxError(
            f"Subtitle streams already removed (orig={orig_subs}, wanted to remove {n_removed})"
            " — concurrent modification?"
        )
    expected = orig_subs - n_removed
    if new_subs != expected:
        raise RemuxVerificationError(
            f"Unexpected subtitle stream count: expected {expected}, got {new_subs}"
        )

    # File size sanity (≥ 50 % of original; ≥ 90 % when the duration was only the container's: dropping
    # subtitle tracks cannot take a tenth of a video away)
    orig_size = os.path.getsize(original_path)
    new_size = os.path.getsize(remuxed_path)
    # Dropping audio tracks can take a real share of a file, so that bound is wider.
    floor = 0.3 if kind == "audio" else (0.9 if wide else 0.5)
    if orig_size > 0 and new_size < orig_size * floor:
        raise RemuxVerificationError(
            f"Remuxed file suspiciously small: {new_size} vs original {orig_size}"
        )

    logger.info(
        "Remux verification passed: dur=%.1fs streams(v=%d a=%d s=%d)",
        new_dur,
        _count(new_info, "video"),
        _count(new_info, "audio"),
        new_subs,
    )


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def check_hardlink_policy(video_path: str) -> bool:
    """Gate every container rewrite on ``remux_hardlink_policy`` (issue #160).

    Most Sonarr/Radarr setups hardlink the library to the download folder;
    a remux rewrites via temp + atomic replace and silently breaks that
    link (disk usage doubles, the seeding copy diverges).

    Returns True when the remux may proceed:
      - ``allow``: always proceed (pre-1.9.5 behaviour).
      - ``warn``:  proceed, but log an auditable warning for linked files.
      - ``skip``:  refuse the remux for files with st_nlink > 1 (default).
    A failed stat never blocks — the remux itself will surface the error.
    """
    try:
        from config import get_settings

        policy = (getattr(get_settings(), "remux_hardlink_policy", "skip") or "skip").lower()
    except Exception:
        policy = "skip"
    if policy == "allow":
        return True
    try:
        nlink = os.stat(video_path).st_nlink
    except OSError:
        return True
    if nlink <= 1:
        return True
    if policy == "warn":
        logger.warning(
            "Remux: %s has %d hardlinks — proceeding anyway "
            "(remux_hardlink_policy=warn); the hardlink will break",
            video_path,
            nlink,
        )
        return True
    logger.info(
        "Remux: skipped — %s has %d hardlinks (remux_hardlink_policy=skip; "
        "set to 'warn' or 'allow' to remux hardlinked files)",
        video_path,
        nlink,
    )
    return False


from utils.file_revision import VideoRevision as FileIdentity

# Only serialize the final check and rename within this worker. Never hold
# this lock during a probe, remux or cross-device backup.
_replace_lock = threading.Lock()


def file_identity(path: str) -> FileIdentity:
    """Identify the input before planning a destructive stream change."""
    from utils.file_revision import video_revision

    try:
        return video_revision(path)
    except OSError as exc:
        raise RemuxError(f"Cannot read {path}: {exc}") from exc


def _assert_unchanged(path: str, before: FileIdentity) -> None:
    """Refuse the swap when the video was replaced or rewritten while it was remuxed.

    The remux takes minutes; a Sonarr upgrade can land meanwhile, and the remuxed copy of the
    old release must not overwrite it.
    """
    if file_identity(path) != before:
        raise RemuxError(f"{path} changed while it was remuxed; nothing was replaced")


def _source_identity(path: str, expected: FileIdentity | None) -> FileIdentity:
    if expected is None:
        return file_identity(path)
    _assert_unchanged(path, expected)
    return expected


def _replace_with_backup(
    video_path: str, tmp_path: str, bak_path: str, identity: FileIdentity
) -> None:
    """Publish a remux only while the original and its backup are intact."""
    from remux.backup_cleanup import record_replacement, remove_origin

    try:
        # Our hardlink advances ctime. Only that change is expected.
        source = file_identity(video_path)
        backup = file_identity(bak_path)
        if source != identity and (source[:-1] != identity[:-1] or backup != source):
            raise RemuxError(f"{video_path} changed during backup")
        # A copy can have a different timestamp resolution on another volume.
        # Check its length and sampled bytes, then pin its own revision.
        if (backup[2], backup[4]) != (source[2], source[4]):
            raise RemuxError(f"{bak_path} does not match the original video")
        _inherit_file_mode(video_path, tmp_path)
        output = file_identity(tmp_path)
        with _replace_lock:
            _assert_unchanged(bak_path, backup)
            _assert_unchanged(video_path, source)
            os.replace(tmp_path, video_path)
            record_replacement(bak_path, video_path, output=output, backup=backup)
    except Exception:
        # Only a redundant hardlink is disposable. After an import the
        # backup may be the only copy of the old file.
        with contextlib_suppress(OSError):
            if os.path.samefile(video_path, bak_path):
                os.unlink(bak_path)
                remove_origin(bak_path)
        raise


def _remove_streams(
    video_path: str,
    streams: list[tuple[int, int]],
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    kind: str = "subtitle",
    *,
    expected_identity: FileIdentity | None = None,
) -> str | None:
    """Remove one or more subtitle (or, with ``kind="audio"``, audio) streams in one pass.

    Parameters
    ----------
    video_path:
        Absolute path to the source video file.
    streams:
        List of (stream_index, subtitle_track_index) tuples.
        stream_index = global ffprobe index (used by ffmpeg -map).
        subtitle_track_index = 0-based subtitle-only index (used by mkvmerge).
    use_reflink:
        Attempt CoW reflink for the backup copy (Btrfs/XFS).
    trash_dir:
        Relative or absolute path for the trash folder (default ".sublarr").
        Backups land in <trash_dir>/trash/<date>/<file>.<timestamp>.bak.

    Returns
    -------
    str | None
        Path to the created backup file, or None when the remux was skipped
        by ``remux_hardlink_policy`` (hardlinked file, policy "skip").

    Raises
    ------
    RemuxError
        On any failure (backend not found, remux error, verification failure).
    """
    if not streams:
        raise RemuxError("No streams specified for removal")

    identity = _source_identity(video_path, expected_identity)
    if not check_hardlink_policy(video_path):
        return None

    backend = _detect_backend(video_path)
    video_dir = os.path.dirname(video_path)
    suffix = os.path.splitext(video_path)[1]

    # For mkvmerge: use global stream indices (same convention as single-stream)
    # For ffmpeg: use global stream indices
    stream_indices = [s[0] for s in streams]
    extra = {} if kind == "subtitle" else {"kind": kind}

    _sweep_orphaned_temps(video_dir)
    fd, tmp_path = _new_remux_temp(video_dir, suffix)
    os.close(fd)

    try:
        logger.info(
            "Remux: starting (%s) — removing %d stream(s) %s from %s",
            backend,
            len(streams),
            stream_indices,
            video_path,
        )
        if backend == "mkvmerge" and _which("mkvmerge"):
            _remux_mkvmerge(video_path, stream_indices, tmp_path, **extra)
        elif backend == "mkvmerge":
            logger.warning(
                "mkvmerge not found — falling back to ffmpeg for MKV "
                "(install mkvtoolnix for better support)"
            )
            _remux_ffmpeg(video_path, stream_indices, tmp_path, **extra)
        else:
            _remux_ffmpeg(video_path, stream_indices, tmp_path, **extra)

        _verify(video_path, tmp_path, n_removed=len(streams), **extra)
        _assert_unchanged(video_path, identity)

        bak_path = _make_backup(video_path, use_reflink, trash_dir)
        _replace_with_backup(video_path, tmp_path, bak_path, identity)
        logger.info("Remux: complete — %d stream(s) removed, backup at %s", len(streams), bak_path)
        return bak_path

    except Exception:
        if os.path.exists(tmp_path):
            with contextlib_suppress(OSError):
                os.unlink(tmp_path)
        raise


def remove_subtitle_streams(
    video_path: str,
    streams: list[tuple[int, int]],
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    *,
    expected_identity: FileIdentity | None = None,
) -> str | None:
    """Remove subtitle streams in one pass; see ``_remove_streams``."""
    return _remove_streams(
        video_path, streams, use_reflink, trash_dir, "subtitle", expected_identity=expected_identity
    )


def remove_audio_streams(
    video_path: str,
    indices: list[int],
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    *,
    expected_identity: FileIdentity | None = None,
) -> str | None:
    """Remove audio streams (global stream indices) in one pass, keeping a backup.

    The result is verified (exactly these audio streams gone, at least one left, video and
    subtitles unchanged, duration and size plausible) before it replaces the original.
    """
    return _remove_streams(
        video_path,
        [(i, 0) for i in indices],
        use_reflink,
        trash_dir,
        "audio",
        expected_identity=expected_identity,
    )


def remove_subtitle_stream(
    video_path: str,
    stream_index: int,
    subtitle_track_index: int,
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    *,
    expected_identity: FileIdentity | None = None,
) -> str | None:
    """Remove a single subtitle stream. Convenience wrapper around remove_subtitle_streams."""
    return remove_subtitle_streams(
        video_path=video_path,
        streams=[(stream_index, subtitle_track_index)],
        use_reflink=use_reflink,
        trash_dir=trash_dir,
        expected_identity=expected_identity,
    )


def get_media_streams(file_path: str, use_cache: bool = True) -> dict:
    """Use container-wide ffprobe indices for stream removal.

    MediaInfo can omit video streams and renumber the remaining tracks. Keep
    the configurable scan engine for read-only scans, never for a rewrite.
    """
    from ass_utils import get_media_streams as scan
    from ass_utils import run_ffprobe

    if use_cache:
        return scan(file_path)
    return run_ffprobe(file_path, use_cache=False)


def make_event_counter(video_path: str, streams=None):
    """Memoised per-file subtitle event counter for the tie-break (see
    ``remux.event_count``). ``streams`` is the probe the caller already holds;
    its MKV statistics tags answer without reading the file. Re-exported here,
    next to ``get_media_streams``, so tests can monkeypatch
    ``remux.make_event_counter``."""
    from remux.event_count import make_event_counter as _impl

    return _impl(video_path, streams=streams)


def remove_foreign_subtitle_streams(
    *,
    video_path: str,
    target_languages: set[str],
    keep_und: bool = False,
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    policy: TrackPolicy | None = None,
    real_sidecar_langs: set[str] | None = None,
) -> str | None:
    """Strip subtitle streams whose language is not in `target_languages`.

    0.71.0 Phase 6 entry point. Run only after all required target-language
    sidecars for this file have been extracted successfully — the sidecars
    are the canonical source, the in-container copies are redundant, and
    removing foreign-language tracks shrinks the container + de-clutters
    the player track list.

    Parameters
    ----------
    video_path:
        Absolute path to the source video.
    target_languages:
        Normalized ISO language codes to keep (e.g. {"ger", "eng"}). If
        empty, this function is a no-op (defensive — never strip all).
    keep_und:
        If True, subtitle tracks with language=und are preserved. Default
        False matches the global `cleanup_foreign_tracks_keep_und`
        setting.
    use_reflink / trash_dir:
        Forwarded to `remove_subtitle_streams` (backup semantics
        preserved — nothing is hard-deleted).
    policy:
        Track variant policy (Task 2's `TrackPolicy`). When None, the
        keep/strip decision uses `LEGACY` — byte-identical to the
        language-only stripping this function has always done.
    real_sidecar_langs:
        Normalized languages with a real (non-MT) sidecar on disk, used
        by policy B (`sidecar_policy="drop_if_real_sidecar"`). Ignored
        under `LEGACY`.

    Returns
    -------
    str | None
        Path to the backup file on cleanup, or None if nothing needed to
        be removed (clean container, empty target set, or no subtitle
        streams at all).
    """
    if not target_languages:
        logger.debug(
            "remove_foreign_subtitle_streams: empty target set, skipping %s",
            video_path,
        )
        return None

    identity = file_identity(video_path)
    # Early hardlink gate — avoids the probe and a misleading "stripping N
    # tracks" log line when the policy would refuse the rewrite anyway.
    if not check_hardlink_policy(video_path):
        return None

    # Uncached: the probe cache is keyed on path + mtime, and the keep/strip
    # decision must describe the file as it is NOW — a rewrite within the
    # mtime resolution (or a restored backup carrying the old mtime) would
    # otherwise be decided from the previous contents.
    try:
        probe = get_media_streams(video_path, use_cache=False)
    except Exception as exc:
        raise RemuxError(f"ffprobe failed on {video_path}: {exc}") from exc

    from services.foreign_tracks.select import LEGACY, select_tracks

    verdicts = select_tracks(
        probe.get("streams", []),
        policy or LEGACY,
        set(target_languages),
        keep_und,
        real_sidecar_langs or set(),
        # Dialogue-events tie-break: lazy, one ffprobe per file, only on a tie.
        count_events=make_event_counter(video_path, streams=probe.get("streams", [])),
    )
    streams_to_remove: list[tuple[int, int]] = [
        (v.index, v.sub_index) for v in verdicts if not v.keep
    ]

    if not streams_to_remove:
        logger.debug("remove_foreign_subtitle_streams: no foreign tracks in %s", video_path)
        return None

    logger.info(
        "remove_foreign_subtitle_streams: stripping %d foreign sub track(s) from %s "
        "(keep=%s, keep_und=%s, policy=%s)",
        len(streams_to_remove),
        video_path,
        sorted(target_languages),
        keep_und,
        policy.mode if policy else "all",
    )
    return remove_subtitle_streams(
        video_path=video_path,
        streams=streams_to_remove,
        use_reflink=use_reflink,
        trash_dir=trash_dir,
        expected_identity=identity,
    )


def remove_subtitle_streams_by_index(
    video_path: str,
    drop_indices: list[int],
    use_reflink: bool = True,
    trash_dir: str = ".sublarr",
    *,
    expected_identity: FileIdentity | None = None,
) -> str | None:
    """Remux ``video_path`` dropping the given subtitle order-indices.

    ``drop_indices`` are 0-based positions among the file's subtitle streams
    (the same ``sub_index`` used elsewhere in probes). They are translated
    internally to mkvmerge's global track IDs (the ffprobe ``stream["index"]``)
    by probing the container — the same probe the twin
    ``remove_foreign_subtitle_streams`` performs — because ``_remux_mkvmerge``
    expects GLOBAL track IDs, not subtitle-relative positions.

    Leaves a ``.bak`` backup in the trash dir; returns its path. No-op
    (returns ``None``) for an empty list, or when none of the supplied indices
    resolve to a real subtitle stream.

    Raises
    ------
    RemuxError
        On backup failure, mkvmerge error, or verification failure.
    """
    if not drop_indices:
        return None

    identity = _source_identity(video_path, expected_identity)
    if not check_hardlink_policy(video_path):
        return None

    # Map subtitle-relative positions (sub_index) -> global ffprobe stream index.
    # _remux_mkvmerge expects GLOBAL track IDs (matching mkvmerge --subtitle-tracks),
    # so we must translate before handing off (mirrors remove_foreign_subtitle_streams).
    try:
        probe = get_media_streams(video_path, use_cache=False)
    except Exception as exc:
        raise RemuxError(f"ffprobe failed on {video_path}: {exc}") from exc

    sub_rel_to_global: dict[int, int] = {}
    sub_only_idx = 0
    for stream in probe.get("streams", []):
        if stream.get("codec_type") != "subtitle":
            continue
        global_idx = stream.get("index")
        if global_idx is not None:
            sub_rel_to_global[sub_only_idx] = global_idx
        sub_only_idx += 1

    streams = sorted((sub_rel_to_global[i], i) for i in set(drop_indices) if i in sub_rel_to_global)
    if not streams:
        logger.debug(
            "remove_subtitle_streams_by_index: no supplied index %s resolves to a "
            "subtitle stream in %s — skipping",
            sorted(set(drop_indices)),
            video_path,
        )
        return None

    return remove_subtitle_streams(
        video_path, streams, use_reflink, trash_dir, expected_identity=identity
    )


def contextlib_suppress(exc_type):
    """Tiny suppress context manager to avoid extra import."""
    import contextlib

    return contextlib.suppress(exc_type)


# ---------------------------------------------------------------------------
# Sidecar cleanup — post-extract language filtering
# ---------------------------------------------------------------------------

# Sidecar extensions we ever produce or import from providers.
_SIDECAR_EXTS = (".ass", ".ssa", ".srt", ".vtt", ".sub")

# Modifier suffixes that can appear between lang and extension:
#   show.en.forced.srt, show.de.sdh.ass, show.en.hi.vtt
# We preserve them so the cleanup knows "lang=en" even when there's a modifier.
# NOTE: deliberately diverges from subtitle_filename.MODIFIERS (lacks bak;
# single trailing token vs. unbounded stacking).
# Every divergence errs toward NOT parsing — an unparsed sidecar is never
# trashed — so keep it that way when editing either table.
_SIDECAR_MODIFIERS = ("forced", "sdh", "hi", "cc", "sign", "signs")


def _parse_sidecar_language(candidate: str, video_base: str) -> str | None:
    """Return the language tag (untreated) of a sidecar, or None if it is not
    a recognisable `<video_base>.<lang>[.<modifier>].<ext>` sidecar.

    The caller is expected to pass the fully-qualified sidecar path plus the
    media file's base (path without video extension). The function is tolerant
    to any of our supported sidecar extensions and to a single optional
    modifier token (forced/sdh/hi/cc/signs).
    """
    base_dir, base_file = os.path.split(video_base)
    name = os.path.basename(candidate)
    if not name.startswith(base_file + "."):
        return None
    ext = os.path.splitext(name)[1].lower()
    if ext not in _SIDECAR_EXTS:
        return None
    remainder = name[len(base_file) + 1 : -len(ext)]  # everything between '.' and '.ext'
    if not remainder:
        return None
    parts = remainder.split(".")
    # Strip a trailing known modifier, e.g. 'en.forced' -> 'en'
    if len(parts) >= 2 and parts[-1].lower() in _SIDECAR_MODIFIERS:
        parts = parts[:-1]
    if len(parts) != 1:
        return None
    return parts[0]


def non_target_language(raw: str | None, keep: set[str]) -> str | None:
    """Only trash known, unambiguous languages outside the profile's variants."""
    from config_language_data import _REVERSE_LANGUAGE_TAGS, normalize_language_code
    from services.sidecar_lookup import matches_language

    if not raw or raw.lower() not in _REVERSE_LANGUAGE_TAGS:
        return None
    language = normalize_language_code(raw)
    if language == "und" or any(matches_language(language, target) for target in keep):
        return None
    return language


def trash_non_target_sidecars(
    video_path: str,
    keep_langs: set[str],
    trash_dir: str = ".sublarr",
) -> list[tuple[str, str]]:
    """Move extracted subtitle sidecars whose language is not in ``keep_langs``
    into the same trash folder used by the remux backup.

    Args:
        video_path: Absolute path to the media file (the sidecars are siblings).
        keep_langs: Normalised ISO 639-1 codes to preserve (e.g. {'de','en'}).
            Callers typically pass the profile's target_languages plus
            source_language when translation is enabled.
        trash_dir: Same semantics as in ``_make_backup`` — relative to the
            media root or absolute.

    Returns a list of ``(original_path, trash_path)`` tuples for logging.
    Unknown language tags (including 'und' and codes that are not in our
    lookup table) are KEPT on disk — we do not destroy data we cannot classify.
    """
    import datetime
    import glob

    from services.sidecar_trash import move_into_folder

    video_base = os.path.splitext(video_path)[0]
    moved: list[tuple[str, str]] = []

    # Build a candidate list across supported extensions.
    # ``glob.escape``: a ``[Group]`` in the directory or file name is a
    # character class to glob. Without the escape the pattern matched nothing
    # under such names and every foreign sidecar there survived every pass.
    candidates: list[str] = []
    for ext in _SIDECAR_EXTS:
        candidates.extend(glob.glob(f"{glob.escape(video_base)}.*{ext}"))

    for candidate in candidates:
        normalised = non_target_language(_parse_sidecar_language(candidate, video_base), keep_langs)
        if normalised is None:
            continue
        # Build the trash destination using the existing helper layout.
        resolved = _resolve_trash_dir(video_path, trash_dir or ".sublarr")
        date_str = datetime.date.today().isoformat()
        dest_dir = os.path.join(resolved, "trash", date_str)
        try:
            dest = move_into_folder(candidate, dest_dir)
            moved.append((candidate, dest))
            logger.info("Sidecar cleanup: trashed %s (lang=%s)", candidate, normalised)
        except OSError as exc:
            logger.warning("Sidecar cleanup: could not trash %s: %s", candidate, exc)
    return moved
