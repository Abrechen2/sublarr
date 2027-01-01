"""Protect translations that may take longer than a library refresh."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from services.agreement_tracks import video_stamp
from services.sidecar_lookup import is_partial, matching_sidecars
from translator.target_resolution import target_sidecar_patterns
from utils.file_revision import linked_revision


def _rejected_revision(path: Path, video: str) -> bytes | None:
    """Only opt-in repairs may replace a previously rejected, unedited subtitle."""
    from db.quality import is_user_modified
    from services.suspect_sidecars import _discounted
    from services.sync_write import read_source

    try:
        if path.is_file() and not path.is_symlink() and not is_user_modified(str(path)):
            raw = read_source(path)
            if _discounted(str(path), video):
                return sha256(raw).digest()
    except (OSError, RuntimeError):
        pass
    return None


@dataclass(frozen=True)
class Guard:
    video: str
    language: str
    stamp: tuple | None
    targets: frozenset[Path]
    backups: tuple[str, ...]
    rejected: dict[Path, bytes]
    preserved: dict[str, str]

    def conflict(self):
        if not self.stamp or video_stamp(self.video) != self.stamp:
            return "The video changed during translation"
        # A new language alias or mixed-case extension cannot be predicted
        # when the job starts. Re-read the directory at the point of use.
        try:
            alternates = {
                name
                for name, parsed in matching_sidecars(self.video, self.language, occupancy=True)
                if not is_partial(parsed) and Path(name) not in self.targets
            }
            if alternates != self.preserved.keys():
                return "A target subtitle arrived or disappeared during translation"
            for name, revision in self.preserved.items():
                if linked_revision(name) != revision:
                    return "A target subtitle changed during translation"
        except OSError:
            return "Unable to check target subtitles"
        for path in self.targets:
            if path in self.rejected:
                if _rejected_revision(path, self.video) != self.rejected[path]:
                    return "A rejected subtitle changed during translation"
            elif path.exists() or path.is_symlink():
                return "A target subtitle arrived during translation"
        return None

    def verify(self, path, data) -> str | None:
        """Return the digest eligible for replacement, or None for exclusive creation."""
        from subtitle_dialogue import dialogue_drop

        reason = self.conflict()
        if reason or Path(path) not in self.targets:
            raise RuntimeError(reason or "Unexpected translation path")
        for saved in self.backups:
            backup = Path(saved)
            if backup.is_symlink() or not backup.is_file() or backup.stat().st_size > 8 * 1024**2:
                raise RuntimeError("Unable to verify previous subtitle")
            if loss := dialogue_drop(backup.read_bytes(), data):
                raise RuntimeError(loss)
        if Path(path) not in self.rejected:
            return None

        from services.subtitle_versions import backup_before_change
        from services.sync_write import read_source

        saved = backup_before_change(str(path))
        if not saved or sha256(read_source(Path(saved))).digest() != self.rejected[Path(path)]:
            raise RuntimeError("Unable to verify the rejected subtitle backup")
        if reason := self.conflict():
            raise RuntimeError(reason)
        return self.rejected[Path(path)].hex()


active_guard: ContextVar[Guard | None] = ContextVar("translation_target_guard", default=None)


@contextmanager
def protect_target(video, language, backups=(), *, allow_rejected=False, preserved=None):
    """Nested fallback must preserve the backup of a user-requested retranslation."""
    previous = active_guard.get()
    if previous and previous.video == video:
        yield previous
        return
    base = str(Path(video).with_suffix(""))
    paths = frozenset(
        Path(base + s) for fmt in ("srt", "ass") for s in target_sidecar_patterns(language, fmt)
    )
    stamp = video_stamp(video)
    rejected = {}
    if allow_rejected:
        for path in paths:
            if revision := _rejected_revision(path, video):
                rejected[path] = revision
    guard = Guard(video, language, stamp, paths, tuple(backups), rejected, preserved or {})
    token = active_guard.set(guard)
    try:
        yield guard
    finally:
        active_guard.reset(token)
