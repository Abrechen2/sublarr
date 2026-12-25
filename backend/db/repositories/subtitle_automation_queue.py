"""Repository for `subtitle_automation_queue` (0.71.0 Phase 3a).

The drain worker uses this repo to:

- `enqueue()` new embedded-extract work when the scanner discovers a
  wanted_item with a matching target-language track. Idempotent by
  `wanted_item_id`: a row that finished (`done`) is reset to `pending`
  on re-enqueue; pending/running/failed rows are kept as-is and their
  existing id is returned.
- `claim_next()` atomically transitions one eligible row to `running`
  and returns it. Eligible = `state='pending'` OR `state='failed'` with
  `next_retry_at <= now`. Implemented as optimistic-lock
  (SELECT candidate, then UPDATE … WHERE id=? AND state=?) so it
  works on SQLite (tests) and Postgres (prod) without dialect-specific
  SQL. Under real concurrency in PG we could add `FOR UPDATE SKIP
  LOCKED` in a follow-up, but the single-replica deployment assumption
  means two workers should not race today.
- `mark_done()` / `mark_failed()` transition the claimed row to its
  terminal / retry state and update bookkeeping fields.
- `get_counts()` feeds the status API (`/api/v1/wanted/automation/status`).
"""

from __future__ import annotations

import hashlib
import os
import stat
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from db.models.core import SubtitleAutomationQueueEntry
from db.repositories.base import BaseRepository

# A worker crash and a reported failure spend the same retry budget.
MAX_ATTEMPTS = 10

# Shortest job first. An `auto_sync` is capped at 600s by ffsubsync, while a
# `sidecar_translate` on this same queue has been measured at ~16 minutes.
# Without this, a sync queued the second its subtitle landed could sit behind
# a run of translations and arrive hours late — and unlike a translation, its
# whole point is that it happens close to the download. The cost is the
# mirror image: a large backlog of syncs delays translations. That is the
# trade this ordering deliberately makes.
_TASK_PRIORITY = case(
    (SubtitleAutomationQueueEntry.task_type == SubtitleAutomationQueueEntry.TASK_AUTO_SYNC, 0),
    else_=1,
)


def input_digest(path: str | None, *, video: bool = False) -> str | None:
    """Hash a bounded, regular sidecar. Never stream a video for queue deduplication."""
    if not path:
        return None
    try:
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            return None
        if video:
            return hashlib.sha256(
                f"{info.st_ino}:{info.st_size}:{info.st_mtime_ns}".encode()
            ).hexdigest()
        if info.st_size > 16 * 1024 * 1024 or not info.st_size:
            return None
        with open(path, "rb") as f:
            data = f.read(info.st_size + 1)
        if len(data) == info.st_size:
            return hashlib.sha256(data).hexdigest()
    except OSError:
        pass
    return None


class SubtitleAutomationQueueRepository(BaseRepository):
    """CRUD + atomic claim for the subtitle automation drain queue."""

    # ----- reads ----------------------------------------------------------
    def get_by_wanted_item(
        self, wanted_item_id: int, *, task_type: str | None = None
    ) -> dict | None:
        """One row for this item, optionally narrowed to a task type.

        Since an item may hold both an extraction and a translation this can
        no longer be ``one_or_none()`` — that raised MultipleResultsFound as
        soon as the second row existed. Without ``task_type`` the oldest row
        wins, which is the pre-1.11.3 row for any item that already had one.
        """
        q = self.session.query(SubtitleAutomationQueueEntry).filter(
            SubtitleAutomationQueueEntry.wanted_item_id == wanted_item_id
        )
        if task_type is not None:
            q = q.filter(SubtitleAutomationQueueEntry.task_type == task_type)
        row = q.order_by(SubtitleAutomationQueueEntry.id.asc()).first()
        return self._to_dict(row) if row else None

    def list_for_item(self, wanted_item_id: int) -> list[dict]:
        """Every queued task for one wanted item, oldest first."""
        rows = (
            self.session.query(SubtitleAutomationQueueEntry)
            .filter(SubtitleAutomationQueueEntry.wanted_item_id == wanted_item_id)
            .order_by(SubtitleAutomationQueueEntry.id.asc())
            .all()
        )
        return [self._to_dict(r) for r in rows]

    def get_counts(self) -> dict[str, int]:
        """Return `{'pending': N, 'running': N, 'failed': N, 'done': N}`."""
        q = self.session.query(
            SubtitleAutomationQueueEntry.state,
            func.count(SubtitleAutomationQueueEntry.id),
        ).group_by(SubtitleAutomationQueueEntry.state)
        counts = {"pending": 0, "running": 0, "failed": 0, "done": 0}
        for state, n in q.all():
            if state in counts:
                counts[state] = n
        return counts

    def list_waiting(self, limit: int = 20) -> tuple[int, list[dict]]:
        """Rows the drain will still pick up, in the order it claims them.

        Waiting means ``pending`` or ``failed`` with a retry scheduled
        (``next_retry_at`` set). Returns ``(total, first `limit` rows)``.
        """
        waiting = or_(
            SubtitleAutomationQueueEntry.state == "pending",
            (SubtitleAutomationQueueEntry.state == "failed")
            & SubtitleAutomationQueueEntry.next_retry_at.isnot(None),
        )
        total = self.session.execute(
            select(func.count()).select_from(SubtitleAutomationQueueEntry).where(waiting)
        ).scalar()
        stmt = (
            select(SubtitleAutomationQueueEntry)
            .where(waiting)
            .order_by(
                _TASK_PRIORITY,
                SubtitleAutomationQueueEntry.next_retry_at.asc().nullsfirst(),
                SubtitleAutomationQueueEntry.created_at.asc(),
            )
            .limit(max(0, limit))
        )
        rows = self.session.execute(stmt).scalars().all()
        return int(total or 0), [self._to_dict(r) for r in rows]

    # ----- writes ---------------------------------------------------------
    def enqueue(
        self,
        *,
        wanted_item_id: int,
        file_path: str,
        target_language: str,
        task_type: str = SubtitleAutomationQueueEntry.TASK_EMBEDDED_EXTRACT,
        source_language: str | None = None,
        video_path: str | None = None,
        radarr_movie_id: int | None = None,
        series_key: int | None = None,
        instance_name: str | None = None,
        only_new: bool = False,
        source_path: str | None = None,
    ) -> int | None:
        """Idempotent enqueue by `(wanted_item_id, task_type, file_path)`.

        With only_new=True return None for an unchanged row, including a
        lost insert race. Existing callers still receive a stable id by default.
        A terminal extraction/translation can reopen for changed input only.

        - No existing row → insert `pending` and return new id.
        - Existing `done` row → reset to `pending`, attempt_count=0, clear
          error/next_retry_at, return existing id.
        - Existing pending/running/unchanged failed row → return existing id
          unchanged.

        The key is not the item alone: an item with an embedded track to
        extract can also have a source sidecar to translate, and enqueueing
        one must not be read as a duplicate of the other.

        `file_path` is in the key because `wanted_item_id` is not durable for
        `auto_sync` — the item is deleted right after the row is written and
        SQLite reuses its rowid, so a later item can inherit the id of a
        still-pending sync. Without the path it would match that row, get it
        back unchanged, and lose its own sync silently.

        `radarr_movie_id` is only meaningful for `foreign_track_cleanup`: a
        movie download's row (`wanted_item_id=0`, per that task's convention)
        carries the Radarr movie id here so the drain can resolve a
        per-movie track-policy override. For `auto_sync` it carries the movie
        owner key and `series_key` the series owner key (negative for
        standalone titles), so the drain can recheck a standalone file against
        its owner folder.
        """
        now = self._now()
        model = SubtitleAutomationQueueEntry
        digest = None
        if task_type == model.TASK_EMBEDDED_EXTRACT:
            digest = input_digest(file_path, video=True)
        elif task_type == model.TASK_SIDECAR_TRANSLATE:
            digest = (
                input_digest(source_path) if source_path else input_digest(file_path, video=True)
            )
        existing = self._find_existing(wanted_item_id, task_type, file_path)
        if existing is not None:
            terminal = existing.state == "failed" and existing.next_retry_at is None
            changed = bool(digest and existing.input_digest and existing.input_digest != digest)
            reopen_terminal = terminal and (
                task_type == model.TASK_FOREIGN_TRACK_CLEANUP or changed
            )
            if terminal and digest and not existing.input_digest:
                # Legacy rows have no evidence of a change. Establish a baseline
                # without resetting attempts, changing timestamps or retrying them.
                self.session.query(model).filter(
                    model.id == existing.id,
                    model.state == "failed",
                    model.next_retry_at.is_(None),
                    model.input_digest.is_(None),
                ).update(
                    {"input_digest": digest, "updated_at": model.updated_at},
                    synchronize_session=False,
                )
                self._commit()
                return None if only_new else existing.id
            if existing.state == "done" or reopen_terminal:
                # Compare-and-set: concurrent schedulers must not both count a
                # reopened task or overwrite a claim by the worker.
                row_id = existing.id
                updated = (
                    self.session.query(model)
                    .filter(
                        model.id == row_id,
                        model.state == existing.state,
                        model.updated_at == existing.updated_at,
                        # Older workers retained the previous retry date on success.
                        or_(model.state == "done", model.next_retry_at.is_(None)),
                    )
                    .update(
                        dict(
                            state="pending",
                            attempt_count=0,
                            last_error=None,
                            next_retry_at=None,
                            video_path=video_path,
                            target_language=target_language,
                            source_language=source_language,
                            radarr_movie_id=radarr_movie_id,
                            series_key=series_key,
                            instance_name=instance_name,
                            updated_at=now,
                            input_digest=digest,
                        ),
                        synchronize_session="fetch",
                    )
                )
                self._commit()
                return row_id if updated or not only_new else None
            return None if only_new else existing.id

        entry = SubtitleAutomationQueueEntry(
            input_digest=digest,
            wanted_item_id=wanted_item_id,
            task_type=task_type,
            file_path=file_path,
            video_path=video_path,
            target_language=target_language,
            source_language=source_language,
            radarr_movie_id=radarr_movie_id,
            series_key=series_key,
            instance_name=instance_name,
            state="pending",
            attempt_count=0,
            created_at=now,
            updated_at=now,
        )
        # A concurrent caller (webhook and wanted search finishing the same
        # item) can insert the same key between the lookup and this INSERT.
        # The savepoint confines the failed flush, so the session — and any
        # batch it is part of — stays usable and the winner's row is returned
        # instead of an IntegrityError that poisons the caller (#81).
        try:
            with self.session.begin_nested():
                self.session.add(entry)
        except IntegrityError:
            winner = self._find_existing(wanted_item_id, task_type, file_path)
            if winner is None:
                raise
            return None if only_new else winner.id
        self._commit()
        return entry.id

    def _find_existing(
        self, wanted_item_id: int, task_type: str, file_path: str
    ) -> SubtitleAutomationQueueEntry | None:
        return (
            self.session.query(SubtitleAutomationQueueEntry)
            .filter(
                SubtitleAutomationQueueEntry.wanted_item_id == wanted_item_id,
                SubtitleAutomationQueueEntry.task_type == task_type,
                SubtitleAutomationQueueEntry.file_path == file_path,
            )
            .one_or_none()
        )

    def claim_next(
        self, *, now: datetime | None = None, task_types: set[str] | None = None
    ) -> dict | None:
        """Atomically claim one eligible row and transition it to `running`.

        Eligibility:
            state = 'pending'
          OR
            state = 'failed' AND next_retry_at <= now

        `task_types` narrows the claim to those kinds of work. The drain
        worker needs it because the task types on this queue no longer share
        one master toggle: `auto_sync` belongs to `auto_sync_after_download`,
        the other two to `subtitle_automation_enabled`. Claiming a row the
        caller is not allowed to run would park it in `running` with nobody
        to finish it. None means no filter.

        Returns the claimed row as a dict, or None if the queue is
        empty / everyone is running / all failures still back off.
        """
        if now is None:
            now = datetime.now(UTC)
        # Find a candidate. Order: pending with NULL next_retry_at first
        # (fresh work), then failed rows by earliest next_retry_at.
        model = SubtitleAutomationQueueEntry
        eligible = or_(
            model.state == "pending", (model.state == "failed") & (model.next_retry_at <= now)
        )
        if task_types is not None:
            eligible &= model.task_type.in_(sorted(task_types))
        stmt = (
            select(model.id)
            .where(eligible)
            .order_by(
                _TASK_PRIORITY,
                model.next_retry_at.asc().nullsfirst(),
                model.created_at.asc(),
                model.id.asc(),
            )
            .limit(1)
        )
        candidate = self.session.execute(stmt).scalar_one_or_none()
        if candidate is None:
            return None

        # A concurrent worker can fail the row again between the SELECT
        # and UPDATE. Recheck the deadline and allowed task types, not only
        # state. Snapshot the winning claim before releasing the write lock,
        # so a late worker cannot take another worker's start time as its own.
        claim = (
            update(model)
            .where(model.id == candidate, eligible)
            .values(state="running", next_retry_at=None, last_started_at=now, updated_at=now)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        if self.session.get_bind().dialect.update_returning:
            row = self.session.execute(claim.returning(model)).scalar_one_or_none()
        else:  # SQLite before 3.35
            won = self.session.execute(claim).rowcount
            row = self.session.get(model, candidate, populate_existing=True) if won else None
        result = self._to_dict(row)
        self._commit()
        return result

    def reclaim_orphaned(self, *, grace_minutes: int = 0) -> int:
        """Return `running` rows whose worker is gone to `pending`.

        `claim_next()` is the only way into `running`, and only
        `mark_done()` / `mark_failed()` lead out of it. When the process
        dies mid-item — restart, SIGKILL, shutdown timeout — the claim
        outlives the thread that held it and nothing ever releases it.
        `enqueue()` keeps an existing `running` row as-is by design, so a
        fresh search does not rescue one either: the item is stranded for
        good.

        Called once at scheduler startup, mirroring
        `scheduler.reconcile_stale_runs()` for the job-run table. At that
        moment no drain worker exists yet in this process, so every
        `running` row is by definition abandoned and the default grace of
        0 is correct. `grace_minutes` exists for callers that run while a
        worker may be live and must not steal an in-flight claim.

        A worker crash consumes one attempt. Requeue immediately unless the
        retry budget is exhausted. An atomic update avoids overwriting work
        completed during recovery and handles large backlogs in one query.
        """
        now = self._now()
        cutoff = now - timedelta(minutes=grace_minutes)
        model = SubtitleAutomationQueueEntry
        exhausted = model.attempt_count + 1 >= MAX_ATTEMPTS
        reclaimed = (
            self.session.query(model)
            .filter(
                model.state == "running",
                func.coalesce(model.last_started_at, model.updated_at) <= cutoff,
            )
            .update(
                {
                    "state": case((exhausted, "failed"), else_="pending"),
                    "attempt_count": model.attempt_count + 1,
                    "next_retry_at": None,
                    "last_error": case(
                        (exhausted, "Interrupted: worker stopped. Attempt limit reached."),
                        else_="Interrupted: worker stopped before finishing. Requeued.",
                    ),
                    "updated_at": now,
                },
                synchronize_session=False,
            )
        )
        self._commit()
        return reclaimed

    def discard_waiting(self, task_types: set[str]) -> int:
        """Drop rows of these types that are waiting for a worker.

        A task type whose feature has been switched off is never claimed
        again: `claim_next` filters on the types the drain is allowed to run,
        so its rows sit `pending` forever, inflate the status counts, and
        misreport work that will not happen as work that is about to.

        Only `pending` and `failed` rows go. A `running` row belongs to a
        worker that is still inside it, and `done` rows are history.

        Deleting rather than parking them is deliberate: the queue is a work
        list, not an audit log, and nothing is lost that the user did not just
        switch off — the subtitle itself is already on disk, only its optional
        follow-up work is dropped. Turning the feature back on queues fresh
        rows from the next download.

        Returns the number of rows removed.
        """
        if not task_types:
            return 0
        removed = (
            self.session.query(SubtitleAutomationQueueEntry)
            .filter(
                SubtitleAutomationQueueEntry.task_type.in_(sorted(task_types)),
                SubtitleAutomationQueueEntry.state.in_(("pending", "failed")),
            )
            .delete(synchronize_session=False)
        )
        self._commit()
        return int(removed or 0)

    def purge_finished(
        self,
        *,
        done_retention_days: int = 7,
        failed_retention_days: int = 30,
    ) -> int:
        """Delete finished rows past their retention window.

        The queue had no retention at all: on 2026-08-27 prod carried 5429
        ``done`` rows (3179 of them for long-deleted wanted items) and
        hundreds of terminal failures back to June. The queue is a work
        list, not an audit log (see ``discard_waiting``).

        Goes: ``done`` older than ``done_retention_days``, and ``failed``
        rows that are *terminal* (``next_retry_at IS NULL``) older than
        ``failed_retention_days`` — the longer window keeps them visible
        for diagnosis. Stays: everything ``pending``/``running``, and every
        ``failed`` row still on the backoff ladder — that is pending work,
        however old.

        Returns the number of rows removed.
        """
        now = self._now()
        done_cutoff = now - timedelta(days=done_retention_days)
        failed_cutoff = now - timedelta(days=failed_retention_days)
        removed = (
            self.session.query(SubtitleAutomationQueueEntry)
            .filter(
                or_(
                    (SubtitleAutomationQueueEntry.state == "done")
                    & (SubtitleAutomationQueueEntry.updated_at < done_cutoff),
                    (SubtitleAutomationQueueEntry.state == "failed")
                    & (SubtitleAutomationQueueEntry.next_retry_at.is_(None))
                    & (SubtitleAutomationQueueEntry.updated_at < failed_cutoff),
                )
            )
            .delete(synchronize_session=False)
        )
        self._commit()
        return int(removed or 0)

    def get_by_id(self, entry_id: int) -> dict | None:
        row = self.session.get(SubtitleAutomationQueueEntry, entry_id)
        return self._to_dict(row) if row else None

    def _finish(
        self,
        entry_id: int,
        state: str,
        *,
        claimed_at: datetime | None,
        error: str | None = None,
        next_retry_at: datetime | None = None,
    ) -> None:
        """A late worker must not finish another worker's newer claim."""
        model = SubtitleAutomationQueueEntry
        query = self.session.query(model).filter(model.id == entry_id)
        if claimed_at is not None:
            query = query.filter(model.state == "running", model.last_started_at == claimed_at)
        now = self._now()
        values = {
            "state": state,
            "last_finished_at": now,
            "last_error": error[:1000] if error is not None else None,
            "next_retry_at": next_retry_at,
            "updated_at": now,
        }
        if state == "failed":
            values["attempt_count"] = model.attempt_count + 1
        query.update(values, synchronize_session=False)
        self._commit()

    def mark_done(self, entry_id: int, *, claimed_at: datetime | None = None) -> None:
        self._finish(entry_id, "done", claimed_at=claimed_at)

    def mark_failed(
        self,
        entry_id: int,
        *,
        error: str,
        next_retry_at: datetime | None,
        claimed_at: datetime | None = None,
    ) -> None:
        self._finish(
            entry_id,
            "failed",
            error=error or "",
            next_retry_at=next_retry_at,
            claimed_at=claimed_at,
        )

    def release_for_retry(
        self, entry_id: int, *, reason: str, claimed_at: datetime | None = None
    ) -> None:
        """Return a claimed row to ``pending`` without spending an attempt.

        For work that stopped because the *scheduler* ran out of time, not
        because the item misbehaved. ``mark_failed`` would increment
        ``attempt_count`` and set a backoff, so an item that happens to be in
        flight whenever the tick times out would climb the retry ladder and
        eventually be buried for something that was never its fault — the same
        shape as the terminal-``failed`` dead path closed in 1.12.2.

        ``next_retry_at`` is cleared for the same reason ``reclaim_orphaned``
        clears it: the item did not earn a wait, so the next drain should pick
        it straight back up. A partly translated file resumes from the
        translation memory, which is written per batch.
        """
        self._finish(entry_id, "pending", error=reason or "", claimed_at=claimed_at)

    # ----- helpers --------------------------------------------------------
    def _now(self) -> datetime:
        return datetime.now(UTC)
