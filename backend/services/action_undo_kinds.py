"""How each undo kind of the action log is checked and reverted (docs/ACTION_LOG.md).

A planner looks at one row without changing anything: is the backup still
there, does the reference point where it may, has the file been changed since
the action? It refuses with an ``UndoRefusedError`` or returns an ``UndoPlan``
whose ``run`` reverts through the restore code the rest of Sublarr uses
(trash restore, ``restore_from_bak``, the remux backup restore, the health-fix
rollback, moving a moved sidecar back). ``run`` checks again first: a background run starts later than the
request that planned it.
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

# An action's own write lands a moment before its row is recorded; a file
# modified later than that (beyond clock jitter on a share) was changed since.
_MTIME_SLACK_S = 5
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


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _fingerprint_of(row) -> dict | None:
    from services.action_log import UNDO_TARGET_KEY

    try:
        details = json.loads(row.details_json) if row.details_json else None
    except (TypeError, ValueError):
        return None
    value = details.get(UNDO_TARGET_KEY) if isinstance(details, dict) else None
    return value if isinstance(value, dict) else None


def check_unchanged(row, path: str) -> None:
    """Refuse when ``path`` was changed after the action of ``row``.

    Exact with the fingerprint ``record_action`` keeps (size and mtime right
    after the action). Rows without one fall back to the mtime against the
    row's time and to a later, not reverted action on the same file.
    """
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return  # nothing there that a restore could overwrite
    except OSError as exc:
        logger.warning("undo: cannot read %s: %s", path, exc)
        raise UndoRefusedError("restore_failed") from exc
    fingerprint = _fingerprint_of(row)
    if fingerprint and _norm(str(fingerprint.get("path", ""))) == _norm(path):
        if (st.st_size, st.st_mtime_ns) != (fingerprint.get("size"), fingerprint.get("mtime_ns")):
            raise UndoRefusedError("changed_since")
        return
    if st.st_mtime > _aware(row.created_at).timestamp() + _MTIME_SLACK_S:
        raise UndoRefusedError("changed_since")
    from db.repositories.activity import ActivityLogRepository

    if ActivityLogRepository().later_change_exists(row):
        raise UndoRefusedError("changed_since")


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
    check_unchanged(row, active)
    return bak, active


def plan_sub_bak(row) -> UndoPlan:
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
        result = restore_batch(media_path, batch_id, all_or_nothing=True)
        if result is None:
            raise UndoRefusedError("backup_missing")
        if result["failed"]:
            logger.warning("undo %d: trash batch %s not restored", row.id, batch_id)
            raise UndoRefusedError("restore_failed")

    return UndoPlan(run=run)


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
    check_unchanged(row, video)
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


def _check_health_fix(row) -> dict:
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
    if not os.path.exists(src):
        raise UndoRefusedError("backup_missing")
    if fix["fixer"] in _FIX_REMOVES_TARGET:
        if os.path.lexists(dst):
            raise UndoRefusedError("target_occupied")
    elif fix.get("fixed_hash") and os.path.isfile(dst):
        from services.subtitle_health.raw_io import md5_bytes

        with open(dst, "rb") as fh:
            if md5_bytes(fh.read()) != fix["fixed_hash"]:
                raise UndoRefusedError("changed_since")
    else:
        check_unchanged(row, dst)
    return fix


def plan_health_fix(row) -> UndoPlan:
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


# ── sidecar_move ─────────────────────────────────────────────────────────────


def _check_sidecar_move(row) -> tuple[str, str]:
    try:
        ref = json.loads(row.undo_ref or "")
    except (TypeError, ValueError):
        raise UndoRefusedError("invalid_ref") from None
    original = ref.get("from") if isinstance(ref, dict) else None
    moved = ref.get("to") if isinstance(ref, dict) else None
    roots = _media_roots()
    if not (isinstance(original, str) and isinstance(moved, str)):
        raise UndoRefusedError("invalid_ref")
    if not _inside(original, roots) or not _inside(moved, roots):
        raise UndoRefusedError("invalid_ref")
    if row.file_path and _norm(row.file_path) != _norm(moved):
        raise UndoRefusedError("invalid_ref")
    if not os.path.isfile(moved):
        raise UndoRefusedError("target_missing")
    if os.path.lexists(original):
        raise UndoRefusedError("target_occupied")
    check_unchanged(row, moved)
    return original, moved


def plan_sidecar_move(row) -> UndoPlan:
    _check_sidecar_move(row)

    def run() -> None:
        import contextlib

        from services.foreign_tracks.sidecars import mark_restored
        from utils.atomic_write import move_no_replace

        original, moved = _check_sidecar_move(row)
        try:
            move_no_replace(moved, original)
        except FileExistsError as exc:
            raise UndoRefusedError("target_occupied") from exc
        except OSError as exc:
            logger.warning("undo %d: moving %s back failed: %s", row.id, moved, exc)
            raise UndoRefusedError("restore_failed") from exc
        with contextlib.suppress(OSError):
            move_no_replace(moved + ".quality.json", original + ".quality.json")
        # Put back by hand: the quarantine flag on it must not trash it again.
        mark_restored(original)

    return UndoPlan(run=run)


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


PLANNERS: dict[str, Callable[[object], UndoPlan]] = {
    "sub_bak": plan_sub_bak,
    "trash_batch": plan_trash_batch,
    "remux_bak": plan_remux_bak,
    "health_fix": plan_health_fix,
    "db": plan_db,
    "sidecar_move": plan_sidecar_move,
}
