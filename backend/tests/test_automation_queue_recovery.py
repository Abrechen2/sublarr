"""Regression cases for interrupted and superseded subtitle automation work."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from db.models.core import SubtitleAutomationQueueEntry as Queue
from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository
from services.subtitle_automation_runner import MAX_ATTEMPTS, SubtitleAutomationRunner


@pytest.fixture
def repo(app_ctx):
    return SubtitleAutomationQueueRepository()


def enqueue(repo, **kw):
    return repo.enqueue(wanted_item_id=42, file_path="/media/old.mkv", target_language="de", **kw)


def test_successful_retry_can_be_queued_again(repo):
    entry = enqueue(repo)
    repo.claim_next()
    repo.mark_failed(entry, error="busy", next_retry_at=datetime.now(UTC) - timedelta(minutes=1))
    retry = repo.claim_next()
    assert retry["id"] == entry
    repo.mark_done(entry)
    assert repo.get_by_id(entry)["next_retry_at"] is None
    assert enqueue(repo, only_new=True) == entry
    assert repo.claim_next()["attempt_count"] == 0


def test_reopen_legacy_done_with_obsolete_retry_date(repo):
    entry = enqueue(repo)
    row = repo.session.get(Queue, entry)
    row.state = "done"
    row.next_retry_at = datetime.now(UTC) - timedelta(days=1)
    repo.session.commit()
    assert enqueue(repo, only_new=True) == entry
    assert repo.get_by_id(entry)["state"] == "pending"


def test_repeated_worker_crashes_stop_at_attempt_limit(repo):
    entry = enqueue(repo)
    for _ in range(MAX_ATTEMPTS):
        assert repo.claim_next()["id"] == entry
        assert repo.reclaim_orphaned() == 1
    row = repo.get_by_id(entry)
    assert row["attempt_count"] == MAX_ATTEMPTS
    assert row["state"] == "failed"
    assert row["next_retry_at"] is None
    assert repo.claim_next() is None


def test_recover_running_with_missing_start_after_grace(repo):
    entry = enqueue(repo)
    row = repo.session.get(Queue, entry)
    row.state = "running"
    row.last_started_at = None
    repo.session.commit()
    assert repo.reclaim_orphaned(grace_minutes=60) == 0
    assert repo.reclaim_orphaned() == 1
    assert repo.get_by_id(entry)["state"] == "pending"


def test_policy_check_exception_does_not_leave_running_row(repo):
    entry = enqueue(repo, task_type=Queue.TASK_FOREIGN_TRACK_CLEANUP)
    with (
        patch(
            "services.subtitle_automation_runner._standalone_task_refusal",
            side_effect=RuntimeError("busy"),
        ),
        patch.object(SubtitleAutomationRunner, "_foreign_track_cleanup") as cleanup,
    ):
        assert SubtitleAutomationRunner(repo).process_one()
    cleanup.assert_not_called()
    row = repo.get_by_id(entry)
    assert row["state"] == "failed"
    assert row["next_retry_at"] is not None


@pytest.mark.parametrize("kind", [Queue.TASK_EMBEDDED_EXTRACT, Queue.TASK_SIDECAR_TRANSLATE])
def test_wanted_id_reassigned_to_other_file_never_touches_old_media(repo, kind):
    entry = enqueue(repo, task_type=kind)
    item = {"id": 42, "file_path": "/media/other.mkv", "target_language": "de"}
    with (
        patch("db.wanted.get_wanted_item", return_value=item),
        patch(
            "wanted_search.process._fallback_translate_file", return_value={"status": "found"}
        ) as translate,
        patch("services.standalone_library.wanted_item_path_refusal", return_value=None) as policy,
    ):
        assert SubtitleAutomationRunner(repo).process_one()
    translate.assert_not_called()
    policy.assert_not_called()
    row = repo.get_by_id(entry)
    assert row["state"] == "failed"
    assert "no longer" in row["last_error"]
    assert row["next_retry_at"] is None


@pytest.mark.parametrize("outcome", ["done", "failed", "aborted"])
def test_worker_finishing_after_reclaim_cannot_replace_newer_claim(repo, outcome):
    from translator.errors import TranslationAbortedError

    entry = enqueue(repo)

    def resume_late(*args, **kwargs):
        assert repo.reclaim_orphaned() == 1
        assert repo.claim_next(now=datetime.now(UTC) + timedelta(seconds=1))["id"] == entry
        if outcome == "failed":
            raise ValueError("the old worker failed")
        if outcome == "aborted":
            raise TranslationAbortedError("the old worker stopped")

    with patch(
        "services.subtitle_automation_runner._extract_embedded_sub", side_effect=resume_late
    ):
        assert SubtitleAutomationRunner(repo).process_one()
    row = repo.get_by_id(entry)
    assert row["state"] == "running"
    assert row["attempt_count"] == 1


def test_legacy_sqlite_timestamp_in_pending_row_does_not_block_queue(repo):
    from sqlalchemy import text

    if repo.session.get_bind().dialect.name != "sqlite":
        pytest.skip("SQLite stores imported timestamps as literal strings")
    entry = enqueue(repo)
    repo.session.execute(
        text("UPDATE subtitle_automation_queue SET updated_at='2026-01-01' WHERE id=:id"),
        {"id": entry},
    )
    repo.session.commit()
    assert repo.claim_next()["id"] == entry


def test_claim_observes_concurrent_retry_deferral(repo):
    from sqlalchemy import event

    entry = enqueue(repo)
    repo.mark_failed(entry, error="first", next_retry_at=datetime.now(UTC) - timedelta(days=1))
    # Simulate another worker having failed and rescheduled the candidate
    # after selection but before the optimistic claim.
    engine = repo.session.get_bind()
    interrupted = False

    def defer(connection, cursor, statement, params, context, many):
        nonlocal interrupted
        if not interrupted and statement.startswith("UPDATE subtitle_automation_queue"):
            interrupted = True
            connection.execute(
                Queue.__table__.update()
                .where(Queue.id == entry)
                .values(next_retry_at=datetime.now(UTC) + timedelta(days=1))
            )

    event.listen(engine, "before_cursor_execute", defer)
    try:
        assert repo.claim_next() is None
        assert interrupted
    finally:
        event.remove(engine, "before_cursor_execute", defer)
    assert repo.get_by_id(entry)["state"] == "failed"


@pytest.mark.parametrize(
    ("path", "matches"),
    [
        ("/media/show.01.en.srt", True),
        ("/media/show.01.en.hi.ass", True),
        ("/media/show.01.en.bak.ass", False),
        ("/media/show.010.en.srt", False),
        ("/other/show.01.en.srt", False),
        ("/media/show.01.mp4", False),
    ],
)
def test_legacy_translation_sidecar_must_belong_to_current_video(repo, path, matches):
    video = "/media/show.01.mkv"
    entry = repo.enqueue(
        wanted_item_id=42,
        file_path=path,
        target_language="de",
        task_type=Queue.TASK_SIDECAR_TRANSLATE,
    )
    with (
        patch("db.wanted.get_wanted_item", return_value={"id": 42, "file_path": video}),
        patch("services.standalone_library.wanted_item_path_refusal", return_value=None),
        patch(
            "wanted_search.process._fallback_translate_file",
            return_value={"status": "skipped", "reason": "target_subtitle_exists"},
        ) as translate,
    ):
        assert SubtitleAutomationRunner(repo).process_one()
    if matches:
        assert translate.call_args.args[0]["file_path"] == video
        assert repo.get_by_id(entry)["state"] == "done"
    else:
        translate.assert_not_called()
        assert repo.get_by_id(entry)["state"] == "failed"
