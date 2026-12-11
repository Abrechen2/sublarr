"""Cleanup runs write ONE action-log summary row each (package C)."""

from __future__ import annotations

import json

import pytest


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


@pytest.mark.parametrize(
    ("action_type", "action"),
    [
        ("scheduled_alias_duplicates", "duplicates_removed"),
        ("signs_cleanup", "signs_cleaned"),
    ],
)
def test_a_cleanup_run_records_one_summary(app_ctx, action_type, action):
    from db.repositories.cleanup import CleanupRepository

    CleanupRepository().log_cleanup(
        action_type=action_type,
        files_processed=10,
        files_deleted=4,
        bytes_freed=1234,
        details_json=json.dumps({"deleted": ["/m/a.srt"]}),
        rule_id=7,
    )
    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == action
    assert row.summary_key == f"{action}_n"
    assert json.loads(row.params_json) == {
        "count": 4,
        "bytes_freed": 1234,
        "rule": action_type,
    }
    details = json.loads(row.details_json)
    assert details["rule_id"] == 7 and details["deleted"] == ["/m/a.srt"]
    assert row.undo_kind is None


@pytest.mark.parametrize(
    "action_type",
    [
        "scheduled_backup_cleanup",
        "old_backups",
        "old_subtitle_baks",
        "scheduled_subtitle_bak_cleanup",
        "scheduled_sidecar_trash_purge",
        "scheduled_foreign_track_sweep",
        "foreign_tracks",
    ],
)
def test_runs_recorded_elsewhere_are_not_doubled(app_ctx, action_type):
    from db.repositories.cleanup import CleanupRepository

    CleanupRepository().log_cleanup(action_type=action_type, files_deleted=3)
    assert _rows() == []


def test_a_run_that_removed_nothing_records_nothing(app_ctx):
    from db.repositories.cleanup import CleanupRepository

    CleanupRepository().log_cleanup(action_type="scheduled_dedup", files_processed=500)
    assert _rows() == []


def test_batch_mode_is_not_committed_early(app_ctx):
    """record_action commits; inside repo.batch() that would split the transaction."""
    from db.repositories.cleanup import CleanupRepository

    repo = CleanupRepository()
    with repo.batch():
        repo.log_cleanup(action_type="dedup_delete", files_deleted=2)
    assert _rows() == []


def test_non_target_cleanup_records_one_row(client, tmp_path, monkeypatch):
    from unittest.mock import patch

    from config import reload_settings

    media = tmp_path / "media"
    media.mkdir()
    (media / "ep.mkv").write_bytes(b"\x00")
    (media / "ep.fr.ass").write_text("x")
    (media / "ep.ru.ass").write_text("x")
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", str(media))
    reload_settings()
    calls = []
    try:
        with (
            patch(
                "db.repositories.profiles.ProfileRepository.get_profiles",
                return_value=[{"source_language": "ja", "target_languages": ["ru"]}],
            ),
            patch(
                "services.action_log.record_action",
                side_effect=lambda action, **kw: calls.append((action, kw)),
            ),
        ):
            dry = client.post("/api/v1/cleanup/non-target-subs", json={"dry_run": True})
            assert dry.get_json()["would_trash"] == 1 and calls == []
            rv = client.post("/api/v1/cleanup/non-target-subs", json={"dry_run": False})
        assert rv.get_json()["trashed"] == 1
        assert len(calls) == 1
        action, kw = calls[0]
        assert action == "trashed"
        assert kw["summary_key"] == "non_target_trashed"
        assert kw["params"]["count"] == 1
        assert "undo_kind" not in kw
    finally:
        monkeypatch.delenv("SUBLARR_MEDIA_PATH")
        reload_settings()


@pytest.mark.parametrize(
    "action_type",
    [
        "dedup_delete",
        "orphaned_delete",
        "language_filter",
        "scheduled_language_filter",
        "format_upgrade",
        "orphan_files",
        "scheduled_orphan_files",
    ],
)
def test_runs_that_record_their_own_restorable_row_add_no_second_one(app_ctx, action_type):
    """Package E records these runs with a trash-batch undo; the history row must not repeat them."""
    from db.repositories.cleanup import CleanupRepository

    CleanupRepository().log_cleanup(action_type=action_type, files_processed=3, files_deleted=3)
    assert _rows() == []
