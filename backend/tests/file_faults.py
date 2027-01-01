"""Faults other programs and bad shares cause between two file operations."""

from __future__ import annotations

import contextlib
import errno
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

_TAKES_FIRST_PATH = ("rename", "replace", "remove", "unlink")

# Runs the program with the process dying right before its n-th file operation.
_CRASH_PRELUDE = """
import os, sys
left = [int(sys.argv.pop(1))]
def dying(real):
    def call(*args, **kwargs):
        left[0] -= 1
        if left[0] == 0:
            os._exit(47)
        return real(*args, **kwargs)
    return call
for name in ("rename", "replace", "remove", "unlink", "fsync"):
    setattr(os, name, dying(getattr(os, name)))
import builtins
real_open = builtins.open
def dying_open(file, mode="r", *args, **kwargs):
    return (dying(real_open) if "x" in mode else real_open)(file, mode, *args, **kwargs)
builtins.open = dying_open
def no_link(*args, **kwargs):
    raise OSError(95, "share cannot link")
share = sys.argv.pop(1)
os.link = dying(os.link) if share == "links" else no_link
if share == "bare":
    import ctypes
    def no_library(*args, **kwargs):
        raise OSError("no exclusive rename here")
    ctypes.CDLL = no_library
"""


@contextlib.contextmanager
def saved_just_before_it_is_taken(path, data: bytes):
    """Another program saves ``path`` right before we move, replace or delete it."""
    path, done = str(path), []
    real_replace = os.replace

    def racing(real):
        def call(*args, **kwargs):
            names = {str(args[0])} if real.__name__ != "replace" else {str(a) for a in args[:2]}
            if path in names and not done:
                done.append(True)
                incoming = Path(path + ".incoming")
                incoming.write_bytes(data)
                real_replace(incoming, path)
            return real(*args, **kwargs)

        return call

    with contextlib.ExitStack() as stack:
        for name in _TAKES_FIRST_PATH:
            stack.enter_context(patch.object(os, name, racing(getattr(os, name))))
        yield
    assert done, f"nothing ever took {path}"


def share_without_links():
    return patch("os.link", side_effect=OSError(errno.EOPNOTSUPP, "share cannot link"))


@contextlib.contextmanager
def share_of_kind(kind: str):
    """``links``, ``no_links``, or ``bare``: no exclusive rename either."""
    with contextlib.ExitStack() as stack:
        if kind != "links":
            stack.enter_context(share_without_links())
        if kind == "bare":
            stack.enter_context(patch("utils.atomic_write._renameat2", None))
        yield


@contextlib.contextmanager
def share_refuses_deletes(folder):
    """Files can be created and renamed in ``folder``, but not deleted."""

    def refusing(real):
        def call(path, *args, **kwargs):
            if os.path.dirname(str(path)) == str(folder):
                raise PermissionError(errno.EACCES, "share denies delete", str(path))
            return real(path, *args, **kwargs)

        return call

    with (
        patch("os.remove", refusing(os.remove)),
        patch("os.unlink", refusing(os.unlink)),
        share_without_links(),
    ):
        yield


@contextlib.contextmanager
def no_writes_in(folder):
    """Names in ``folder`` can be neither taken nor removed."""

    def refusing(real):
        def call(path, *args, **kwargs):
            if os.path.dirname(str(path)) == str(folder):
                raise PermissionError(errno.EACCES, "read-only folder", str(path))
            return real(path, *args, **kwargs)

        return call

    with contextlib.ExitStack() as stack:
        for name in _TAKES_FIRST_PATH:
            stack.enter_context(patch.object(os, name, refusing(getattr(os, name))))
        yield


def run_and_crash(program: str, *args, before_call: int, share: str = "links") -> bool:
    """Run ``program`` in a process that dies before its n-th file operation.

    True when it died, False when it finished with fewer operations.
    """
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _CRASH_PRELUDE + program,
            str(before_call),
            share,
            *map(str, args),
        ],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
    )
    assert result.returncode in (0, 47), result.stderr[-2000:]
    return result.returncode == 47
