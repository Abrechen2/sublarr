"""Protect existing sidecars until a re-translation has produced a real replacement."""

from __future__ import annotations

import logging
import os

from security_utils import is_safe_path
from services.sidecar_lookup import is_partial, matching_sidecars
from services.sidecar_trash import get_trash_root, restore_batch
from services.trash_actions import TrashBatch
from translator.target_resolution import target_sidecar_patterns
from utils.file_revision import linked_revision

logger = logging.getLogger(__name__)


class TargetConflictError(Exception):
    """The job must not start when an old target cannot be safely retired."""

    def __init__(self, path: str, reason: str):
        super().__init__(f"{path}: {reason}")
        self.path = path


class RetranslationTargets:
    """One reversible trash batch covering every alias of the requested language.

    Only confirm the trash action after checking the new file on disk. A
    cancelled queue entry, a skip, and a pending transcription have no output.
    """

    def __init__(self, video: str, language: str):
        base = os.path.splitext(video)[0]
        self.paths = {
            base + pattern
            for fmt in ("ass", "srt")
            for pattern in target_sidecar_patterns(language, fmt)
        }
        # Preserve the actual spelling for rollback. A main-track request
        # never retires a distinct SDH, forced or other alternate track.
        suffixes = {path.lower() for path in self.paths}
        self.preserved: dict[str, str] = {}
        for path, parsed in matching_sidecars(video, language):
            if not parsed.modifiers and path.lower() in suffixes:
                self.paths.add(path)
            elif not is_partial(parsed):
                # Only a requested retranslation may run beside an existing
                # full alternate. Never let a later arrival inherit that right.
                try:
                    self.preserved[path] = linked_revision(path)
                except OSError as exc:
                    raise TargetConflictError(path, "cannot verify alternate subtitle") from exc
        self.video = video
        self.language = language
        self.batch = TrashBatch()
        self.finished = False

    def guard(self):
        from translator.target_guard import protect_target

        return protect_target(
            self.video,
            self.language,
            (e["trashed"] for e in self.batch.entries),
            preserved=self.preserved,
        )

    def _safe_trash(self) -> bool:
        return not (
            os.path.islink(get_trash_root(self.batch.media_path))
            or os.path.islink(self.batch.batch_dir)
        )

    def changed(self) -> bool:
        """Check the same targets at worker start and just before publication."""
        with self.guard() as guard:
            return guard.conflict() is not None

    def stage(self) -> None:
        try:
            for path in sorted(self.paths):
                if not os.path.lexists(path):
                    continue
                if (
                    os.path.islink(path)
                    or os.path.islink(path + ".quality.json")
                    or not self._safe_trash()
                ):
                    raise TargetConflictError(path, "refusing to move a symlink")
                reason = self.batch.move(path)
                if reason:
                    raise TargetConflictError(path, reason)
        except Exception:
            if self.batch.entries:
                self.finish(None)
            elif self._safe_trash():
                # Remove the planned manifest if the very first move failed.
                self.batch.close()
            raise

    def _installed(self, result: dict | None) -> bool:
        if not result or not result.get("success") or (result.get("stats") or {}).get("skipped"):
            return False
        path = result.get("output_path")
        if not isinstance(path, str) or path not in self.paths:
            return False
        try:
            return (
                is_safe_path(path, self.batch.media_path)
                and not os.path.islink(path)
                and os.path.isfile(path)
                and os.path.getsize(path) > 0
            )
        except OSError:
            return False

    def finish(self, result: dict | None) -> bool:
        """Restore on failure, never over a new file, and retain undo for conflicts."""
        if self.finished:
            return False
        self.finished = True
        installed = self._installed(result)
        batch = self.batch
        if not batch.entries:
            return installed
        if not self._safe_trash():
            logger.error("Unsafe trash directory for retranslation batch %s", batch.batch_id)
            return installed
        # A refused move may have written a planned entry into the manifest.
        batch.close()
        if not installed:
            logger.info("No replacement written; restoring translation batch %s", batch.batch_id)
            try:
                restored = restore_batch(batch.media_path, batch.batch_id)
                if restored and not restored["failed"]:
                    return False
                if restored and restored["paths"]:
                    # Undo must not reference files that were already restored.
                    batch.entries = [
                        e for e in batch.entries if e["original"] not in restored["paths"]
                    ]
                    batch.close()
            except OSError:
                logger.exception("Could not restore retranslation batch %s", batch.batch_id)
            logger.warning(
                "Retranslation originals remain in trash batch %s: %s", batch.batch_id, batch.moved
            )
        batch.record(
            "trashed",
            summary_key="retranslate_replaced",
            status="success" if installed else "warning",
            trigger="manual",
        )
        return installed
