"""The foreign-track cleanup queue remembers the instance of the title (Forgejo #69).

The drain reads the track-policy override of the title; without the instance a row queued
for instance B/12 read A/12's override (Codex review of 1.24.0, finding 2).
"""

from __future__ import annotations

from unittest.mock import patch

from db.models.core import SubtitleAutomationQueueEntry as Q
from db.repositories.subtitle_automation_queue import SubtitleAutomationQueueRepository


def test_the_instance_is_stored_and_claimed(app_ctx):
    repo = SubtitleAutomationQueueRepository()
    entry_id = repo.enqueue(
        wanted_item_id=12,
        file_path="/m/B.mkv",
        target_language="de",
        task_type=Q.TASK_FOREIGN_TRACK_CLEANUP,
        instance_name="Sonarr 4K",
    )
    assert repo.get_by_id(entry_id)["instance_name"] == "Sonarr 4K"


def test_a_reopened_row_takes_the_new_instance(app_ctx):
    repo = SubtitleAutomationQueueRepository()
    entry_id = repo.enqueue(
        wanted_item_id=12,
        file_path="/m/x.mkv",
        target_language="de",
        task_type=Q.TASK_FOREIGN_TRACK_CLEANUP,
        instance_name="A",
    )
    repo.mark_done(entry_id)
    repo.enqueue(
        wanted_item_id=12,
        file_path="/m/x.mkv",
        target_language="de",
        task_type=Q.TASK_FOREIGN_TRACK_CLEANUP,
        instance_name="B",
    )
    assert repo.get_by_id(entry_id)["instance_name"] == "B"


def test_a_row_without_instance_is_the_default(app_ctx):
    repo = SubtitleAutomationQueueRepository()
    entry_id = repo.enqueue(
        wanted_item_id=1,
        file_path="/m/y.mkv",
        target_language="de",
        task_type=Q.TASK_FOREIGN_TRACK_CLEANUP,
    )
    assert not repo.get_by_id(entry_id)["instance_name"]


def test_the_drain_resolves_the_policy_of_that_instance(app_ctx, tmp_path):
    from services.subtitle_automation_runner import SubtitleAutomationRunner

    video = tmp_path / "v.mkv"
    video.write_bytes(b"x")
    seen = {}

    def fake_run(item, path, target_languages=None):
        seen.update(item)
        return "skipped"

    runner = SubtitleAutomationRunner.__new__(SubtitleAutomationRunner)
    with (
        patch("services.foreign_track_cleanup.cleanup_keep_languages", return_value=["de"]),
        patch(
            "services.foreign_track_cleanup.maybe_run_foreign_track_cleanup", side_effect=fake_run
        ),
    ):
        try:
            runner._foreign_track_cleanup(12, str(video), "de", None, "Sonarr 4K")
        except Exception:  # noqa: BLE001 — only the item handed to the cleanup matters here
            pass
    assert seen.get("instance_name") == "Sonarr 4K"
