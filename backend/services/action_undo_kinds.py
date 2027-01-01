"""How each undo kind of the action log is checked and reverted (docs/ACTION_LOG.md).

A planner looks at one row without changing anything: is the backup still
there, does the reference point where it may, has the file been changed since
the action? It refuses with an ``UndoRefusedError`` or returns an ``UndoPlan``
whose ``run`` reverts through the restore code the rest of Sublarr uses
(trash restore, ``restore_from_bak``, the remux backup restore, the health-fix
rollback). ``run`` checks again first: a background run starts later than the
request that planned it.

A process can die between the restore and the note that the entry is undone. A
planner that finds its goal already reached (exactly the recorded bytes are back)
therefore returns a plan that only finishes, instead of a refusal.
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# Copy rate assumed for a container backup that must be copied across drives.
_COPY_BYTES_PER_S = 60 * 1024 * 1024
# Health fixes that take the file away: anything at the path now is newer work.
_FIX_REMOVES_TARGET = frozenset({"trash_sidecar", "quarantine_sidecar", "metadata_correction"})
# Health fixes that rewrite a video: restored in the background, under the media gate.
_FIX_REWRITES_VIDEO = frozenset({"remux_track"})
# DB-only reverts: table -> columns an undo may write back. Nothing else.
DB_REVERTIBLE: dict[str, frozenset[str]] = {"wanted_items": frozenset({"status"})}

MESSAGES = {
    "not_found": "This entry no longer exists.",
    "not_undoable": "This action cannot be undone.",
    "already_undone": "This action has already been undone.",
    "undo_in_progress": "This action is being undone right now.",
    "expired": "The backup for this action has expired.",
    "backup_missing": "The backup of this action is gone, so it cannot be undone.",
    "changed_since": (
        "The file was changed after this action. Undoing it would overwrite the newer "
        "version, so nothing was changed."
    ),
    "target_occupied": (
        "A file has been saved at the original place since. Nothing was overwritten."
    ),
    "target_missing": "What this action changed no longer exists.",
    "video_missing": (
        "The video this subtitle belonged to was renamed or removed. Nothing was moved."
    ),
    "invalid_ref": "The undo information of this entry is not valid.",
    "busy": "Other media work is running. Try again in a few minutes.",
    "restore_failed": "Undo failed. Nothing was changed.",
}
_HTTP_STATUS = {
    "not_found": 404,
    "expired": 410,
    "backup_missing": 410,
    "target_missing": 410,
    "restore_failed": 500,
}


class UndoRefusedError(Exception):
    """The undo did not happen; ``code`` says why (machine-readable)."""

    def __init__(self, code: str):
        super().__init__(MESSAGES[code])
        self.code = code
        self.message = MESSAGES[code]
        self.http_status = _HTTP_STATUS.get(code, 409)


@dataclass(frozen=True)
class UndoPlan:
    run: Callable[[], None]
    background: bool = False
    estimate_s: float = 0.0
    # Tidying that must wait until the entry is marked undone.
    after: Callable[[], None] | None = None

    @property
    def estimate_minutes(self) -> int:
        return max(1, math.ceil(self.estimate_s / 60))


def _norm(path: str) -> str:
    return os.path.normpath(path)


def _inside(path: str, roots: list[str]) -> bool:
    from security_utils import is_safe_path

    return bool(path) and any(is_safe_path(path, root) for root in roots)


def _media_roots() -> list[str]:
    from services.trash_locations import media_paths

    return media_paths()


def _fingerprint_of(row) -> dict | None:
    from services.action_log import UNDO_TARGET_KEY

    try:
        details = json.loads(row.details_json) if row.details_json else None
    except (TypeError, ValueError):
        return None
    value = details.get(UNDO_TARGET_KEY) if isinstance(details, dict) else None
    return value if isinstance(value, dict) else None


def check_unchanged(row, path: str, *, backup: str | None = None) -> None:
    """Require evidence for both ends of a restore, including the backup.

    An older record with just size and mtime cannot distinguish an external
    rewrite. Leave both files alone when the evidence is missing or unreadable.
    """
    from services.action_log import file_fingerprint

    saved = _fingerprint_of(row)
    if not saved or _norm(str(saved.get("path", ""))) != _norm(path):
        raise UndoRefusedError("changed_since")
    video = row.undo_kind == "remux_bak" or (
        row.undo_kind == "health_fix" and "video_revision" in saved
    )
    if backup is not None:
        recorded_backup = saved.pop("backup", None)
        if not recorded_backup or file_fingerprint(backup, video=video) != recorded_backup:
            raise UndoRefusedError("changed_since")
    if row.undo_kind == "sub_bak" and not os.path.lexists(path):
        return  # the restore must create this name exclusively
    if file_fingerprint(path, video=video) != saved:
        raise UndoRefusedError("changed_since")


def _finish_restored(path: str) -> UndoPlan:
    """An earlier run brought ``path`` back and died: only its bookkeeping is left."""
    from services.subtitle_restore import mark_restored_safely

    logger.info("undo: %s is back already", path)
    return UndoPlan(run=lambda: mark_restored_safely(path))


# ── sub_bak ──────────────────────────────────────────────────────────────────


def _check_sub_bak(row) -> tuple[str, str]:
    from subtitle_filename import active_path_for_bak, find_existing_bak, is_version_backup

    bak = row.undo_ref or ""
    active = active_path_for_bak(bak) if bak else None
    roots = _media_roots()
    if not active or not _inside(bak, roots) or not _inside(active, roots):
        raise UndoRefusedError("invalid_ref")
    if row.file_path and _norm(row.file_path) != _norm(active):
        raise UndoRefusedError("invalid_ref")
    if not os.path.isfile(bak):
        raise UndoRefusedError("backup_missing")
    if not is_version_backup(bak):
        existing = find_existing_bak(active)
        if existing is None or _norm(existing) != _norm(bak):
            # restore_from_bak would swap in a different backup than this row's
            raise UndoRefusedError("invalid_ref")
    check_unchanged(row, active, backup=bak)
    return bak, active


def _sub_bak_is_back(row) -> bool:
    """The file holds the recorded backup, not what the action left there."""
    from services.sidecar_move import holds

    saved = _fingerprint_of(row) or {}
    path, backup = str(saved.get("path") or ""), saved.get("backup")
    before = backup.get("sha256") if isinstance(backup, dict) else None
    return (
        bool(before)
        and before != saved.get("sha256")
        and (not row.file_path or _norm(row.file_path) == _norm(path))
        and _inside(path, _media_roots())
        and holds(path, before)
    )


def plan_sub_bak(row) -> UndoPlan:
    if _sub_bak_is_back(row):
        return _finish_restored(row.file_path or _fingerprint_of(row)["path"])
    _check_sub_bak(row)

    def run() -> None:
        from services import subtitle_restore, subtitle_versions
        from subtitle_filename import is_version_backup

        bak, active = _check_sub_bak(row)
        try:
            if is_version_backup(bak):
                # The version this row took; the current state is kept as a new one.
                result = subtitle_versions.restore_version(active, bak)
            else:
                result = subtitle_restore.restore_from_bak(active)
        except subtitle_restore.RestoreError as exc:
            logger.warning("undo %d: restore of %s failed: %s", row.id, active, exc)
            raise UndoRefusedError("restore_failed") from exc
        if result.get("warning"):
            logger.warning("undo %d: restored, but %s", row.id, result["warning"])

    return UndoPlan(run=run)


# ── trash_batch ──────────────────────────────────────────────────────────────

_BLOCKER_CODES = {
    "missing": "backup_missing",
    "unsafe": "invalid_ref",
    "occupied": "target_occupied",
    "changed": "changed_since",
}


def _check_trash(row) -> tuple[str, str]:
    from config import get_settings
    from services.sidecar_trash import batch_blockers

    batch_id = row.undo_ref or ""
    if not batch_id.isalnum():
        raise UndoRefusedError("invalid_ref")
    media_path = getattr(get_settings(), "media_path", "/media")
    blockers = batch_blockers(media_path, batch_id)
    if blockers is not None:
        raise UndoRefusedError(_BLOCKER_CODES[blockers[0]])
    return media_path, batch_id


def plan_trash_batch(row) -> UndoPlan:
    _check_trash(row)

    def run() -> None:
        from services.sidecar_trash import restore_batch

        media_path, batch_id = _check_trash(row)
        # The manifest stays until the entry is marked undone: after a crash in
        # between it is what proves that every file is back.
        result = restore_batch(media_path, batch_id, all_or_nothing=True, keep_record=True)
        if result is None:
            raise UndoRefusedError("backup_missing")
        if result["failed"]:
            logger.warning("undo %d: trash batch %s not restored", row.id, batch_id)
            raise UndoRefusedError("restore_failed")

    def after() -> None:
        from config import get_settings
        from services.sidecar_trash import drop_empty_batch, get_batch_dir

        media_path = getattr(get_settings(), "media_path", "/media")
        drop_empty_batch(get_batch_dir(media_path, row.undo_ref))

    return UndoPlan(run=run, after=after)


# ── remux_bak ────────────────────────────────────────────────────────────────


def _copy_estimate_s(src: str, dst: str) -> float:
    """0 when a rename will do, else the time to copy ``src`` next to ``dst``."""
    try:
        src_st = os.stat(src)
        if src_st.st_dev == os.stat(os.path.dirname(dst)).st_dev:
            return 0.0
        return src_st.st_size / _COPY_BYTES_PER_S
    except OSError:
        return 0.0


def _check_remux(row) -> tuple[str, str]:
    from remux.backup_cleanup import read_origin
    from services.trash_locations import remux_trash_paths

    bak = row.undo_ref or ""
    if not _inside(bak, remux_trash_paths()):
        raise UndoRefusedError("invalid_ref")
    if not os.path.isfile(bak):
        raise UndoRefusedError("backup_missing")
    # A backup restores only onto the video it was taken from (#47).
    video = read_origin(bak)
    if video is None or not _inside(video, _media_roots()):
        raise UndoRefusedError("invalid_ref")
    if row.file_path and _norm(row.file_path) != _norm(video):
        raise UndoRefusedError("invalid_ref")
    if not os.path.isfile(video):
        raise UndoRefusedError("target_missing")
    check_unchanged(row, video, backup=bak)
    return bak, video


def _in_media_slot(label: str, work: Callable[[], None]) -> None:
    """Run ``work`` holding the media IO gate every remux writer takes."""
    from services.media_io_gate import MediaGateBusyError, media_io_gate

    try:
        with media_io_gate.slot(label):
            work()
    except MediaGateBusyError as exc:
        raise UndoRefusedError("busy") from exc


def plan_remux_bak(row) -> UndoPlan:
    bak, video = _check_remux(row)

    def restore() -> None:
        from remux.backup_cleanup import restore_backup_file

        bak_now, video_now = _check_remux(row)
        try:
            restore_backup_file(bak_now, video_now)
        except OSError as exc:
            logger.warning("undo %d: restore of %s failed: %s", row.id, video_now, exc)
            raise UndoRefusedError("restore_failed") from exc
        logger.info("undo %d: %s restored from %s", row.id, video_now, bak_now)

    return UndoPlan(
        run=lambda: _in_media_slot(f"undo {row.id}", restore),
        background=True,
        estimate_s=_copy_estimate_s(bak, video),
    )


# ── health_fix ───────────────────────────────────────────────────────────────


def _load_health_fix(row) -> dict:
    from services.subtitle_health import store
    from services.trash_locations import remux_trash_paths

    try:
        fix_id = int(row.undo_ref or "")
    except ValueError:
        raise UndoRefusedError("invalid_ref") from None
    fix = store.get_fix(fix_id)
    if fix is None:
        raise UndoRefusedError("invalid_ref")
    if not fix.get("reversible") or not fix.get("trashed_original_path"):
        raise UndoRefusedError("not_undoable")
    src, dst = fix["trashed_original_path"], fix["target_path"]
    roots = _media_roots()
    if not _inside(dst, roots) or not _inside(src, roots + remux_trash_paths()):
        raise UndoRefusedError("invalid_ref")
    return fix


def _health_fix_is_back(fix: dict) -> bool:
    """The original went from its backup to its place: an earlier undo got that far."""
    from services.subtitle_health.fixers.rollback import matches_digest

    return (
        fix["fixer"] not in _FIX_REWRITES_VIDEO
        and bool(fix.get("original_hash"))
        and not os.path.lexists(fix["trashed_original_path"])
        and matches_digest(fix["target_path"], fix["original_hash"])
    )


def _check_health_fix(row) -> dict:
    from services.subtitle_health.fixers.rollback import matches_digest

    fix = _load_health_fix(row)
    src, dst = fix["trashed_original_path"], fix["target_path"]
    if not os.path.exists(src):
        raise UndoRefusedError("backup_missing")

    if fix["fixer"] in _FIX_REWRITES_VIDEO:
        from remux.backup_cleanup import check_replacement

        if not fix.get("original_hash") or not fix.get("fixed_hash"):
            raise UndoRefusedError("changed_since")
        try:
            # Leave full video digests to the worker holding the media gate.
            check_replacement(src, dst)
        except OSError as exc:
            raise UndoRefusedError("changed_since") from exc
        return fix
    if fix["fixer"] == "metadata_correction" and not fix.get("original_hash"):
        raise UndoRefusedError("changed_since")
    if fix.get("original_hash") and not matches_digest(src, fix["original_hash"]):
        raise UndoRefusedError("changed_since")
    if fix["fixer"] in _FIX_REMOVES_TARGET:
        if os.path.lexists(dst):
            raise UndoRefusedError("target_occupied")
        if fix["fixer"] == "metadata_correction":
            from services.subtitle_health.fixers.metadata_correction import slot_taken

            if slot_taken(dst, besides=src):
                raise UndoRefusedError("target_occupied")
    elif fix.get("original_hash") and not os.path.lexists(dst):
        pass  # interrupted between the two renames; the restore creates the name exclusively
    elif fix.get("fixed_hash"):
        if not matches_digest(dst, fix["fixed_hash"]):
            raise UndoRefusedError("changed_since")
    else:
        check_unchanged(row, dst)
    return fix


def plan_health_fix(row) -> UndoPlan:
    fix = _load_health_fix(row)
    if _health_fix_is_back(fix):
        return _finish_restored(fix["target_path"])
    fix = _check_health_fix(row)

    def rollback() -> None:
        from services.subtitle_health.fixers.rollback import apply as rollback_apply

        checked = _check_health_fix(row)
        result = rollback_apply(checked["id"])
        if not result.get("restored"):
            logger.warning("undo %d: health fix rollback refused: %s", row.id, result)
            raise UndoRefusedError("restore_failed")

    if fix["fixer"] in _FIX_REWRITES_VIDEO:
        return UndoPlan(
            run=lambda: _in_media_slot(f"undo {row.id}", rollback),
            background=True,
            estimate_s=_copy_estimate_s(fix["trashed_original_path"], fix["target_path"]),
        )
    return UndoPlan(run=rollback)


# ── db ───────────────────────────────────────────────────────────────────────


def _check_db(row):
    import sqlalchemy as sa

    from extensions import db

    try:
        ref = json.loads(row.undo_ref or "")
    except (TypeError, ValueError):
        raise UndoRefusedError("invalid_ref") from None
    if not isinstance(ref, dict) or "old" not in ref:
        raise UndoRefusedError("invalid_ref")
    table_name, column = ref.get("table"), ref.get("column")
    if column not in DB_REVERTIBLE.get(table_name, ()):
        raise UndoRefusedError("invalid_ref")
    table = db.metadata.tables.get(table_name)
    if table is None or not isinstance(ref.get("id"), int):
        raise UndoRefusedError("invalid_ref")
    current = db.session.execute(sa.select(table.c[column]).where(table.c.id == ref["id"])).first()
    if current is None:
        raise UndoRefusedError("target_missing")
    if "new" in ref and current[0] != ref["new"]:
        raise UndoRefusedError("changed_since")
    return table, column, ref


def plan_db(row) -> UndoPlan:
    _check_db(row)

    def run() -> None:
        import sqlalchemy as sa

        from extensions import db

        table, column, ref = _check_db(row)
        values = {column: ref["old"]}
        if "updated_at" in table.c:
            values["updated_at"] = datetime.now(UTC)
        try:
            db.session.execute(sa.update(table).where(table.c.id == ref["id"]).values(values))
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            logger.warning("undo %d: db revert failed: %s", row.id, exc)
            raise UndoRefusedError("restore_failed") from exc

    return UndoPlan(run=run)


# ── sidecar_move ────────────────────────────────────────────


def _check_sidecar_move(row) -> tuple[str, str]:
    """``(moved file, original place)`` when the move can be reverted whole.

    Only the contents count: they are recorded before the file moves, and a copy to
    its new name gets another time stamp.
    """
    destination = row.file_path or ""
    original = row.undo_ref or ""
    roots = _media_roots()
    if (
        not destination
        or not original
        or not (_inside(destination, roots) and _inside(original, roots))
    ):
        raise UndoRefusedError("invalid_ref")
    if not os.path.lexists(destination):
        raise UndoRefusedError("target_missing")
    from providers.download_manager import _video_for_sidecar
    from services.sidecar_move import has_sidecar_for_path, holds

    saved = _fingerprint_of(row) or {}
    if _norm(str(saved.get("path", ""))) != _norm(destination) or not holds(
        destination, saved.get("sha256")
    ):
        raise UndoRefusedError("changed_since")
    # Under its old name the subtitle would belong to no video: nothing plays it, and
    # the next scan takes it for the wrong file it once was.
    if _video_for_sidecar(original) is None:
        raise UndoRefusedError("video_missing")
    if os.path.lexists(original) or has_sidecar_for_path(original, row.language or ""):
        raise UndoRefusedError("target_occupied")
    return destination, original


def _sidecar_move_is_back(row) -> bool:
    from services.sidecar_move import holds

    destination, original = row.file_path or "", row.undo_ref or ""
    return (
        bool(destination)
        and _inside(original, _media_roots())
        and not os.path.lexists(destination)
        and holds(original, (_fingerprint_of(row) or {}).get("sha256"))
    )


def plan_sidecar_move(row) -> UndoPlan:
    if _sidecar_move_is_back(row):
        return _finish_restored(row.undo_ref)
    _check_sidecar_move(row)

    def run() -> None:
        from services.sidecar_move import move_without_overwrite
        from services.subtitle_restore import mark_restored_safely

        destination, original = _check_sidecar_move(row)
        try:
            moved = move_without_overwrite(
                destination, original, expected_sha256=_fingerprint_of(row)["sha256"]
            )
        except OSError as exc:
            logger.warning("undo %d: moving %s back failed: %s", row.id, destination, exc)
            raise UndoRefusedError("restore_failed") from exc
        if not moved:
            raise UndoRefusedError("target_occupied")
        # The subtitle was blocked for this episode when it moved: the user put it
        # back, so the next full scan must not quarantine it again.
        mark_restored_safely(original)

    return UndoPlan(run=run)


PLANNERS: dict[str, Callable[[object], UndoPlan]] = {
    "sub_bak": plan_sub_bak,
    "trash_batch": plan_trash_batch,
    "remux_bak": plan_remux_bak,
    "health_fix": plan_health_fix,
    "db": plan_db,
    "sidecar_move": plan_sidecar_move,
}
