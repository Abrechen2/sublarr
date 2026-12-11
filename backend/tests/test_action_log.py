"""The central action log: record_action, the legacy log_activity wrapper, title resolution."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def test_model_carries_the_action_log_columns(app_ctx):
    from db.models.activity import ActivityLog

    cols = {c.key for c in ActivityLog.__mapper__.column_attrs}
    assert {
        "action",
        "triggered_by",
        "job_id",
        "job_run_id",
        "series_id",
        "movie_id",
        "episode_id",
        "standalone_series_id",
        "standalone_movie_id",
        "instance_name",
        "subject_title",
        "language",
        "summary_key",
        "params_json",
        "undo_kind",
        "undo_ref",
        "undo_expires_at",
        "undone_at",
    } <= cols
    index_cols = {tuple(c.name for c in ix.columns) for ix in ActivityLog.__table__.indexes}
    assert {("created_at",), ("action", "created_at"), ("series_id",)} <= index_cols


def test_record_action_writes_every_field(app_ctx):
    from services.action_log import record_action

    expires = datetime.now(UTC) + timedelta(days=30)
    row_id = record_action(
        "hi_removed",
        trigger="manual",
        file_path="/media/tv/Hell's Paradise/Season 01/HP - S01E01.de.ass",
        series_id=12,
        episode_id=345,
        instance_name="",
        subject_title="Hell's Paradise",
        language="de",
        params={"removed": 14},
        details={"tool": "hi"},
        undo_kind="sub_bak",
        undo_ref="/media/tv/.sublarr/backups/x.bak",
        undo_expires_at=expires,
    )
    assert isinstance(row_id, int)
    (row,) = _rows()
    assert row.action == "hi_removed"
    assert row.event_type == "cleanup"
    assert row.triggered_by == "manual"
    assert row.series_id == 12 and row.episode_id == 345
    assert row.subject_title == "Hell's Paradise"
    assert row.language == "de"
    assert row.summary_key == "hi_removed"
    assert json.loads(row.params_json) == {"removed": 14}
    assert json.loads(row.details_json) == {"tool": "hi"}
    assert row.undo_kind == "sub_bak"
    assert row.undo_ref.endswith("x.bak")
    assert row.undo_expires_at is not None
    assert row.undone_at is None


def test_record_action_rejects_an_unknown_undo_kind_but_still_records(app_ctx, caplog):
    from services.action_log import record_action

    with caplog.at_level(logging.WARNING, logger="services.action_log"):
        record_action("trashed", undo_kind="magic", undo_ref="x", subject_title="T")
    (row,) = _rows()
    assert row.action == "trashed"
    assert row.undo_kind is None and row.undo_ref is None
    assert "undo_kind" in caplog.text


def test_record_action_never_raises_and_says_why(app_ctx, monkeypatch, caplog):
    from db.repositories import activity as repo_mod
    from services.action_log import record_action

    def _boom(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(repo_mod.ActivityLogRepository, "insert", _boom)
    with caplog.at_level(logging.WARNING, logger="services.action_log"):
        assert record_action("downloaded", subject_title="X") is None
    assert "disk full" in caplog.text


def test_record_action_outside_an_app_context_does_not_raise(caplog):
    from services.action_log import record_action

    with caplog.at_level(logging.WARNING, logger="services.action_log"):
        assert record_action("downloaded", subject_title="X") is None
    assert "downloaded" in caplog.text


def test_title_and_ids_come_from_the_wanted_item_of_the_video(app_ctx):
    from db.models.core import WantedItem
    from extensions import db
    from services.action_log import record_action

    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type="episode",
            file_path="/media/tv/Frieren/Season 01/Frieren - S01E02.mkv",
            title="Frieren — S01E02 [DE]",
            season_episode="S01E02",
            sonarr_series_id=7,
            sonarr_episode_id=70,
            instance_name="anime",
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()

    # A sidecar next to the video resolves through the video's folder.
    record_action("synced", file_path="/media/tv/Frieren/Season 01/Frieren - S01E02.de.ass")
    (row,) = _rows()
    assert row.subject_title == "Frieren"
    assert row.series_id == 7
    assert row.instance_name == "anime"
    # The exact episode is known only when the video path itself matched.
    record_action("extracted", file_path="/media/tv/Frieren/Season 01/Frieren - S01E02.mkv")
    row = _rows()[-1]
    assert row.episode_id == 70


def test_title_falls_back_to_the_folder_name(app_ctx):
    from services.action_log import record_action

    record_action("trashed", file_path="/media/tv/Hell's Paradise/Season 1/HP - S01E03.en.srt")
    record_action("extracted", file_path="/media/movies/Perfect Blue (1997)/Perfect Blue.mkv")
    first, second = _rows()
    assert first.subject_title == "Hell's Paradise"
    assert second.subject_title == "Perfect Blue (1997)"


def test_standalone_series_title_comes_from_its_table(app_ctx):
    from db.models.standalone import StandaloneSeries
    from extensions import db
    from services.action_log import record_action

    now = datetime.now(UTC)
    db.session.add(
        StandaloneSeries(
            id=3, title="Dungeon Meshi", folder_path="/m/dm", created_at=now, updated_at=now
        )
    )
    db.session.commit()

    record_action("downloaded", standalone_series_id=3)
    (row,) = _rows()
    assert row.subject_title == "Dungeon Meshi"


def test_trigger_is_manual_inside_a_request_and_webhook_on_webhook_routes(app_ctx):
    from services.action_log import record_action

    with app_ctx.test_request_context("/api/v1/tools/remove-hi", method="POST"):
        record_action("hi_removed", subject_title="A")
    with app_ctx.test_request_context("/api/v1/webhook/sonarr", method="POST"):
        record_action("downloaded", subject_title="B")
    record_action("downloaded", subject_title="C")
    manual, webhook, unknown = _rows()
    assert manual.triggered_by == "manual"
    assert webhook.triggered_by == "webhook"
    assert unknown.triggered_by is None


def test_trigger_and_job_come_from_the_scheduled_run_on_this_thread(app_ctx):
    from services.action_log import record_action
    from services.scheduler import cancellation

    event = cancellation.begin_run("wanted_search")
    token = cancellation.activate(event)
    try:
        record_action("searched")
    finally:
        cancellation.deactivate(token)
        cancellation.end_run("wanted_search", event)
    (row,) = _rows()
    assert row.triggered_by == "schedule"
    assert row.job_id == "wanted_search"


def test_log_activity_keeps_working_and_sets_the_action(app_ctx):
    from db.activity import log_activity

    log_activity("download", file_path="/m/a/b.de.srt", details={"language": "de"})
    log_activity("download", file_path="/m/a/b.de.srt", status="rollback")
    log_activity("delete", file_path="/m/v.mkv", details={"action": "stream_sweep"})
    log_activity("delete", file_path="/m/v.mkv", details={"action": "audio_cleanup"})
    log_activity("search", details={"found": 1})
    log_activity("scan", details={"added": 1})
    log_activity("translate", file_path="/m/a/b.de.ass", status="warning")
    log_activity("extract", file_path="/m/a/b.mkv")
    log_activity("delete", file_path="/m/a/b.de.srt")
    actions = [r.action for r in _rows()]
    assert actions == [
        "downloaded",
        "rolled_back",
        "stream_swept",
        "audio_cleaned",
        "searched",
        "scanned",
        "translated",
        "extracted",
        "trashed",
    ]
    assert [r.event_type for r in _rows()][:3] == ["download", "download", "delete"]
    assert _rows()[0].language == "de"


def test_every_action_belongs_to_exactly_one_group():
    from services.action_log import ACTION_GROUPS, ACTIONS, group_of

    seen = [a for actions in ACTION_GROUPS.values() for a in actions]
    assert len(seen) == len(set(seen))
    assert set(seen) == set(ACTIONS)
    assert set(ACTION_GROUPS) == {
        "download",
        "translation",
        "extraction",
        "cleanup",
        "delete",
        "scan",
        "sync",
        "repair",
        "other",
    }
    assert group_of("no_such_action") == "other"


def test_migration_backfill_mapping_matches_the_service():
    """The migration keeps a frozen copy of the legacy mapping; it must agree today."""
    from db.migrations.versions.al1_action_log import legacy_action
    from services.action_log import action_from_legacy

    cases = [
        ("download", "success", None),
        ("download", "rollback", None),
        ("delete", "success", {"action": "stream_sweep"}),
        ("delete", "success", {"action": "audio_cleanup"}),
        ("delete", "failed", {"error": "x"}),
        ("search", "success", None),
        ("scan", "success", None),
        ("translate", "warning", None),
        ("extract", "success", None),
        ("mystery", "success", None),
    ]
    for event_type, status, details in cases:
        assert legacy_action(event_type, status, details) == action_from_legacy(
            event_type, status, details
        )
