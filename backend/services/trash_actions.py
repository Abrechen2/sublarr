"""Restorable trash for paths that used to delete subtitles for good.

``TrashBatch`` moves sidecars into one batch of the sidecar trash
(``services.sidecar_trash``: manifest, trash page, ``subtitle_trash_retention_days``)
and records the action with a ``trash_batch`` undo reference, so
``POST /api/v1/activity/<id>/undo`` restores it (docs/ACTION_LOG.md).

``collect_trash()`` opens a batch for a whole run: the cleanup executors'
``_trash_path`` puts every subtitle into it instead of the flat
``.sublarr/trash/<date>/`` folder, which had no manifest and no restore.

Safety: a file the batch refuses (outside the primary media folder, not a
subtitle, no room for a copy to another drive, a move that fails) stays where
it is and the refusal is returned; the caller reports it and must not delete
or overwrite the file instead.
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

logger = logging.getLogger(__name__)

# Free space a copy to another drive must leave.
TRASH_FREE_SPACE_MARGIN = 64 * 1024 * 1024

_ACTIVE: ContextVar[TrashBatch | None] = ContextVar("sublarr_trash_batch", default=None)


def _free_bytes(path: str) -> int:
    return shutil.disk_usage(path).free


def _same_device(path: str, directory: str) -> bool:
    probe = directory
    while not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return os.stat(path).st_dev == os.stat(probe).st_dev


class TrashBatch:
    """One restorable trash batch, filled file by file."""

    def __init__(self, media_path: str | None = None) -> None:
        # Settings are read on first use: opening a batch around a run must not
        # fail before the run's own checks (an unreachable mount, say) answer.
        self._media_path = media_path
        self.batch_id = uuid.uuid4().hex
        self.entries: list[dict] = []
        self._created_at = datetime.now(UTC).isoformat()
        self._has_manifest = False
        self._names: set[str] = set()

    @property
    def media_path(self) -> str:
        if self._media_path is None:
            from config import get_settings

            self._media_path = getattr(get_settings(), "media_path", "/media")
        return self._media_path

    @property
    def batch_dir(self) -> str:
        from services.sidecar_trash import get_batch_dir

        return get_batch_dir(self.media_path, self.batch_id)

    @property
    def moved(self) -> list[str]:
        return [e["original"] for e in self.entries]

    def accepts(self, path: str) -> bool:
        """True when the trash page can restore ``path`` (primary media folder, subtitle)."""
        from security_utils import is_safe_path
        from subtitle_filename import SUBTITLE_EXTS

        ext = os.path.splitext(path)[1].lstrip(".").lower()
        return ext in SUBTITLE_EXTS and is_safe_path(path, self.media_path)

    def _write_manifest(self, files: list[dict]) -> None:
        from services.sidecar_trash import write_manifest

        write_manifest(self.batch_dir, self.batch_id, files, created_at=self._created_at)
        self._has_manifest = True

    def _plan(self, path: str, digest: str) -> dict:
        """Durably note where ``path`` will lie, before it moves."""
        from services.sidecar_trash import plan_entry

        name = os.path.basename(path)
        if name.casefold() in self._names or os.path.lexists(os.path.join(self.batch_dir, name)):
            name = f"{uuid.uuid4().hex[:8]}_{name}"
        self._names.add(name.casefold())
        entry = {
            "original": path,
            "trashed": os.path.join(self.batch_dir, name),
            "sha256": digest,
        }
        if self._has_manifest:
            plan_entry(self.batch_dir, entry)
        else:
            self._write_manifest([entry])
        return entry

    def _check_space(self, path: str) -> None:
        os.makedirs(self.batch_dir, exist_ok=True)
        if _same_device(path, self.batch_dir):
            return  # a rename, no copy
        size = os.path.getsize(path)
        free = _free_bytes(self.batch_dir)
        if free < size + TRASH_FREE_SPACE_MARGIN:
            raise OSError(f"not enough free space in the trash ({free} bytes free)")

    def move(self, path: str, *, expected_sha256: str | None = None) -> str | None:
        """Move ``path`` into the batch. Returns None, or why it stayed.

        The manifest holds the file's entry before it moves. With
        ``expected_sha256`` a file changed since the caller looked at it stays.
        """
        from services.sidecar_trash import trash_refusal, trash_sidecar
        from utils.file_revision import file_sha256

        refusal = trash_refusal(path, self.media_path, self.batch_dir)
        if refusal:
            return refusal
        try:
            digest = file_sha256(path)
            if expected_sha256 is not None and digest != expected_sha256:
                raise OSError("File changed since it was checked")
            self._check_space(path)
            entry = self._plan(path, digest)
        except OSError as exc:
            logger.warning("trash: %s stays where it is: %s", path, exc)
            return str(exc)
        name = os.path.basename(entry["trashed"])
        _trashed, error = trash_sidecar(path, self.media_path, self.batch_dir, name, digest)
        if error:
            logger.warning("trash: could not trash %s: %s", path, error)
            return error
        self.entries.append(entry)
        return None

    def close(self) -> None:
        """Write the final manifest; drop the folder of a batch that stayed empty."""
        if self.entries:
            try:
                self._write_manifest(self.entries)
            except OSError as exc:
                # Every file is listed already, in the manifest or the plan file.
                logger.warning("trash: final manifest of %s failed: %s", self.batch_id, exc)
            return
        if self._media_path is None:
            return  # never used: nothing was created
        from services.sidecar_trash import drop_empty_batch

        drop_empty_batch(self.batch_dir)

    def undo_kwargs(self) -> dict:
        """``record_action`` undo arguments, or {} when nothing was moved."""
        if not self.entries:
            return {}
        from config import get_settings

        days = int(getattr(get_settings(), "subtitle_trash_retention_days", 0) or 0)
        expires = datetime.now(UTC) + timedelta(days=days) if days > 0 else None
        return {
            "undo_kind": "trash_batch",
            "undo_ref": self.batch_id,
            "undo_expires_at": expires,
        }

    def record(self, action: str, **kwargs) -> int | None:
        """One action-log row for the batch (count, paths, undo). Never raises."""
        from services.action_log import record_action

        moved = self.moved
        params = {"count": len(moved), **(kwargs.pop("params", None) or {})}
        details = {"batch_id": self.batch_id, "paths": moved[:50]}
        details.update(kwargs.pop("details", None) or {})
        kwargs.setdefault("file_path", moved[0] if moved else None)
        return record_action(action, params=params, details=details, **self.undo_kwargs(), **kwargs)


def trash_files(paths: list[str]) -> tuple[TrashBatch, list[tuple[str, str]]]:
    """Move ``paths`` into one batch. Returns the closed batch and ``(path, why)``
    for every file that stayed."""
    batch = TrashBatch()
    failed = []
    for path in paths:
        error = batch.move(path)
        if error:
            failed.append((path, error))
    batch.close()
    return batch, failed


@contextmanager
def collect_trash() -> Iterator[TrashBatch]:
    """Collect every ``trash_into_active_batch`` call inside into one batch."""
    batch = TrashBatch()
    token = _ACTIVE.set(batch)
    try:
        yield batch
    finally:
        _ACTIVE.reset(token)
        batch.close()


def trash_into_active_batch(path: str) -> bool | None:
    """Move ``path`` into the batch of the enclosing ``collect_trash``.

    True when moved; None when no batch is open or it cannot keep the file
    (the caller falls back to its own trash); False when the move failed.
    """
    batch = _ACTIVE.get()
    if batch is None or not batch.accepts(path):
        return None
    return batch.move(path) is None


def trash_replaced_targets(paths: list[str], **record_kwargs) -> list[tuple[str, str]]:
    """Move the existing targets a retranslation replaces into one batch.

    Records one ``trashed`` row (undo: the batch) for what moved. Returns
    ``(path, why)`` for every target that stayed: the caller must then not
    retranslate, or the new file would overwrite it.
    """
    existing = [p for p in paths if os.path.lexists(p)]
    if not existing:
        return []
    batch, failed = trash_files(existing)
    if batch.moved:
        batch.record(
            "trashed",
            summary_key="retranslate_replaced",
            status="warning" if failed else "success",
            **record_kwargs,
        )
    return failed
