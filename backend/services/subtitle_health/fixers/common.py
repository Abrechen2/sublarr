"""Shared fixer helpers: atomic write, cue counting, validation, backup."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from services.subtitle_health.text_utils import decode_with_confidence


class FixValidationError(Exception):
    """Raised when a fix would change the cue structure unexpectedly."""


def count_cues(raw: bytes) -> int:
    import pysubs2

    text, _enc, _conf = decode_with_confidence(raw)
    try:
        subs = pysubs2.SSAFile.from_string(text)
    except Exception:
        return 0
    return sum(1 for ev in subs.events if not ev.is_comment and ev.text.strip())


def validate_cue_count(before: bytes, after: bytes) -> None:
    b, a = count_cues(before), count_cues(after)
    if b != a:
        raise FixValidationError(f"cue count changed {b} -> {a}")


def atomic_write_bytes(
    path: str, data: bytes, *, replace: bool = True, previous: Revision | None = None
) -> bool:
    """Delegate to the shared helper: readable mode, sweepable ``.sublarr-`` temp.

    Return False if the checked subtitle changed while the temp file was
    written. Other I/O errors bubble up to the caller.
    """
    from utils.atomic_write import atomic_write_bytes as _shared_atomic_write_bytes

    expected = hashlib.sha256(previous.data).hexdigest() if previous is not None else None
    try:
        _shared_atomic_write_bytes(path, data, replace=replace, expected_sha256=expected)
    except OSError as exc:
        if previous is not None and exc.errno in {errno.EBUSY, errno.EINVAL, errno.ENOENT}:
            return False
        raise
    return True


@dataclass(frozen=True)
class Revision:
    data: bytes
    device: int
    inode: int
    modified_ns: int
    changed_ns: int


LINKED_FILE = "the file is a symbolic link"
LINK_OUTSIDE_MEDIA = "a linked folder leads outside the media folder"


def link_refusal(path: str) -> str | None:
    """Why ``path`` must not be changed because of a link, or None.

    A link in place of the file itself, broken or not, is always refused. Linked
    folders are common (the media folder itself, a season on another drive) and
    fine as long as the real location is still inside the media folder.
    """
    from config import get_settings
    from security_utils import is_safe_path

    file = Path(path)
    if file.is_symlink():
        return LINKED_FILE
    if any(parent.is_symlink() for parent in file.parents) and not is_safe_path(
        path, getattr(get_settings(), "media_path", "/media")
    ):
        return LINK_OUTSIDE_MEDIA
    return None


def has_link(path: str) -> bool:
    """True when a link makes ``path`` unsafe to change (see ``link_refusal``)."""
    return link_refusal(path) is not None


def read_revision(path: str) -> Revision | None:
    """Read one bounded regular file, identifying replacements even with identical bytes."""
    try:
        if has_link(path):
            return None
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size > 8 * 1024**2:
            return None
        with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as fh:
            data = fh.read(before.st_size)
            info = os.fstat(fh.fileno())
        if (
            not os.path.samestat(before, info)
            or not os.path.samestat(info, os.lstat(path))
            or len(data) != info.st_size
            or info.st_mtime_ns != before.st_mtime_ns
            or info.st_ctime_ns != before.st_ctime_ns
        ):
            return None
        return Revision(data, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
    except OSError:
        return None


def _linked_below(path: str, root: str) -> bool:
    """True when a folder between ``root`` and ``path`` is a link: our own trash never is."""
    expected = os.path.join(os.path.realpath(root), os.path.relpath(path, root))
    return os.path.realpath(path) != os.path.normpath(expected)


def trash_paths(path: str) -> tuple[str, str] | None:
    from config import get_settings
    from security_utils import is_safe_path
    from services.sidecar_trash import get_batch_dir
    from subtitle_filename import SUBTITLE_EXTS

    media = getattr(get_settings(), "media_path", "/media")
    batch = get_batch_dir(media, "subtitle_health")
    if (
        Path(path).suffix[1:].lower() not in SUBTITLE_EXTS
        or not is_safe_path(path, media)
        or not is_safe_path(batch, media)
        or has_link(path)
        or _linked_below(batch, media)
    ):
        return None
    return media, batch


def backup_sidecar(path: str) -> str | None:
    """Create and verify an independent rollback copy without touching active metadata."""
    paths = trash_paths(path)
    if not paths:
        return None
    source = read_revision(path)
    if source is None:
        return None
    batch = Path(paths[1])
    target = str(batch / (uuid.uuid4().hex + Path(path).suffix))
    try:
        batch.mkdir(parents=True, exist_ok=True)
        if has_link(target) or os.path.lexists(target):
            return None
        atomic_write_bytes(target, source.data, replace=False)
        copy = read_revision(target)
        if copy is None or copy.data != source.data:
            return None
        return target
    except OSError:
        return None
