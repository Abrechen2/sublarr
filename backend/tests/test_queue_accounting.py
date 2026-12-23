"""Regression cases for duplicate search handoffs and changing sources."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository
from services.wanted_search_filters import (
    _enqueue_embedded_items,
    _enqueue_sidecar_items,
    available_queue_items,
)


@pytest.mark.parametrize("local", [False, True])
def test_count_only_new_work_and_reopen_once(app_ctx, tmp_path, local):
    video = tmp_path / "Episode.mkv"
    video.write_bytes(b"video")
    source = tmp_path / "Episode.en.srt"
    source.write_bytes(b"signs")
    row = dict(
        id=52,
        file_path=str(video),
        target_language="de",
        existing_sub="embedded_ass",
        _local_source_path=str(source),
        _local_source_language="en",
    )
    call = _enqueue_sidecar_items if local else _enqueue_embedded_items
    repo = SubtitleAutomationQueueRepository()

    def submit():
        return call([row], SimpleNamespace())

    assert submit() == ([], 1)
    assert submit() == ([], 0)
    job = repo.claim_next()
    assert submit() == ([], 0)
    repo.mark_failed(job["id"], error="retry", next_retry_at=datetime.now(UTC) + timedelta(days=1))
    assert submit() == ([], 0)
    repo.mark_failed(job["id"], error="terminal", next_retry_at=None)
    assert submit() == ([], 0)
    assert repo.claim_next() is None
    if local:
        source.touch()
        assert submit() == ([], 0)
        source.write_bytes(b"lines")
    else:
        video.write_bytes(b"replacement video")
    assert submit() == ([], 1)
    assert submit() == ([], 0)
    job = repo.claim_next()
    assert job["last_error"] is None
    repo.mark_done(job["id"])
    assert submit() == ([], 1)


def test_terminal_sources_do_not_starve_next_page(app_ctx, tmp_path):
    repo = SubtitleAutomationQueueRepository()
    source = tmp_path / "input.srt"
    source.write_bytes(b"unchanged")
    items = [
        dict(
            id=i,
            file_path=str(tmp_path / f"{i}.mkv"),
            target_language="de",
            _local_source_path=str(source),
        )
        for i in range(1, 102)
    ]
    for item in items[:100]:
        key = repo.enqueue(
            wanted_item_id=item["id"],
            file_path=item["file_path"],
            target_language="de",
            task_type="sidecar_translate",
        )
        repo.mark_failed(key, error="no dialogue", next_retry_at=None)
    for _ in range(2):
        assert available_queue_items(items, []) == ([items[-1]], [])
    assert repo.get_counts()["failed"] == 100
    source.write_bytes(b"dialogue")
    assert available_queue_items(items, []) == (items, [])
