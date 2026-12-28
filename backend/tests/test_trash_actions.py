"""Paths that deleted or overwrote subtitles for good now keep them restorable.

Each test runs the real path on real files and then undoes it through
``POST /api/v1/activity/<id>/undo``: duplicates, cleanup rules and the old
target of a retranslation go into a restorable trash batch; a repair and a
combine that replace a file keep the old one as a version. A failure leaves
the file where it was.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

_SRT = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"


@pytest.fixture
def media(client, temp_dir, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", temp_dir)
    from config import reload_settings

    reload_settings()
    show = os.path.join(temp_dir, "Show", "Season 01")
    os.makedirs(show)
    return show


def _write(path: str, text: str = _SRT) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _rows(app, action: str | None = None) -> list:
    from db.models.activity import ActivityLog
    from extensions import db

    with app.app_context():
        db.session.expire_all()
        query = db.session.query(ActivityLog)
        if action:
            query = query.filter(ActivityLog.action == action)
        rows = query.order_by(ActivityLog.id).all()
        db.session.expunge_all()
        return rows


def _undo(client, row_id: int):
    return client.post(f"/api/v1/activity/{row_id}/undo")


# ── TrashBatch ───────────────────────────────────────────────────────────────


def test_batch_moves_files_into_a_restorable_batch(client, media):
    from services.trash_actions import TrashBatch

    first = _write(os.path.join(media, "Show - S01E01.de.srt"))
    second = _write(os.path.join(media, "Show - S01E02.de.srt"))
    batch = TrashBatch()

    assert batch.move(first) is None
    assert batch.move(second) is None
    batch.close()

    assert not os.path.exists(first) and not os.path.exists(second)
    trash = client.get("/api/v1/library/trash").get_json()["batches"]
    assert batch.batch_id in [b["batch_id"] for b in trash]


def test_batch_refuses_what_the_trash_cannot_restore(client, media, temp_dir, tmp_path):
    from services.trash_actions import TrashBatch

    outside = _write(str(tmp_path / "Other - S01E01.de.srt"))
    video = _write(os.path.join(media, "Show - S01E01.mkv"), "video")
    batch = TrashBatch()

    assert batch.move(outside) is not None
    assert batch.move(video) is not None
    batch.close()

    assert os.path.exists(outside) and os.path.exists(video)
    assert batch.moved == []


def test_batch_refuses_a_copy_to_another_drive_without_space(client, media, monkeypatch):
    import services.trash_actions as ta

    sidecar = _write(os.path.join(media, "Show - S01E01.de.srt"))
    monkeypatch.setattr(ta, "_same_device", lambda _a, _b: False)
    monkeypatch.setattr(ta, "_free_bytes", lambda _p: 10)
    batch = ta.TrashBatch()

    assert batch.move(sidecar) is not None
    batch.close()

    assert _read(sidecar) == _SRT


# ── dedup ────────────────────────────────────────────────────────────────────


def test_dedup_trashes_duplicates_and_the_row_undoes_it(client, media):
    keep = _write(os.path.join(media, "Show - S01E01.de.srt"))
    dup = _write(os.path.join(media, "Show - S01E01.ger.srt"))

    resp = client.post(
        "/api/v1/cleanup/duplicates/delete", json={"groups": [{"keep": keep, "delete": [dup]}]}
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["total_deleted"] == 1
    assert not os.path.exists(dup)
    (row,) = _rows(client.application, "duplicates_removed")
    assert row.undo_kind == "trash_batch"

    assert _undo(client, row.id).status_code == 200
    assert _read(dup) == _SRT
    assert os.path.exists(keep)


# ── cleanup rules ────────────────────────────────────────────────────────────


def test_cleanup_rule_trashes_into_one_batch_the_row_undoes(client, media):
    from services.cleanup_executors import execute_language_filter

    fr = _write(os.path.join(media, "Show - S01E01.fr.srt"))
    es = _write(os.path.join(media, "Show - S01E02.es.srt"))
    de = _write(os.path.join(media, "Show - S01E01.de.srt"))

    with client.application.app_context():
        result = execute_language_filter(
            os.path.dirname(os.path.dirname(media)), {"keep_languages": ["de"]}
        )

    assert result["deleted"] == 2
    assert not os.path.exists(fr) and not os.path.exists(es)
    (row,) = _rows(client.application, "cleanup_rule_applied")
    assert row.undo_kind == "trash_batch"

    assert _undo(client, row.id).status_code == 200
    assert os.path.exists(fr) and os.path.exists(es) and os.path.exists(de)


def test_permanent_cleanup_is_recorded_as_not_undoable(client, media):
    from services.cleanup_executors import execute_language_filter

    fr = _write(os.path.join(media, "Show - S01E01.fr.srt"))
    root = os.path.dirname(os.path.dirname(media))

    with client.application.app_context():
        execute_language_filter(root, {"keep_languages": ["de"], "permanent_delete": True})

    assert not os.path.exists(fr)
    (row,) = _rows(client.application, "deleted")
    assert row.undo_kind is None


def test_a_dry_run_records_nothing(client, media):
    from services.cleanup_executors import execute_language_filter

    _write(os.path.join(media, "Show - S01E01.fr.srt"))
    root = os.path.dirname(os.path.dirname(media))

    with client.application.app_context():
        execute_language_filter(root, {"keep_languages": ["de"]}, dry_run=True)

    assert _rows(client.application) == []


def test_orphan_delete_route_trashes_into_a_batch(client, media):
    orphan = _write(os.path.join(media, "Gone - S01E01.de.srt"))

    resp = client.post("/api/v1/cleanup/orphaned/delete", json={"file_paths": [orphan]})

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert not os.path.exists(orphan)
    (row,) = _rows(client.application, "orphans_removed")
    assert _undo(client, row.id).status_code == 200
    assert _read(orphan) == _SRT


# ── retranslate ──────────────────────────────────────────────────────────────


def _retranslate_setup(client, media):
    from db.config import save_config_entry
    from db.wanted import upsert_wanted_item

    video = _write(os.path.join(media, "Show - S01E01.mkv"), "video")
    target = _write(os.path.join(media, "Show - S01E01.de.srt"), "old translation")
    with client.application.app_context():
        save_config_entry("translation_enabled", "true")
        item_id, _ = upsert_wanted_item(item_type="episode", file_path=video, target_language="de")
    return item_id, target


def test_retranslate_trashes_the_old_target_restorably(client, media, monkeypatch):
    monkeypatch.setattr(
        "routes.translate.retranslate.submit_background", lambda fn, *a, **k: fn(*a, **k)
    )
    item_id, target = _retranslate_setup(client, media)

    with (
        patch("db.jobs.get_job", return_value=None),
        patch(
            "routes.translate.retranslate._run_job",
            side_effect=lambda job: {
                "success": True,
                "output_path": _write(os.path.splitext(target)[0] + ".ass", "new translation"),
                "stats": {"format": "ass"},
            },
        ),
    ):
        resp = client.post(f"/api/v1/retranslate/{item_id}")

    assert resp.status_code == 202, resp.get_data(as_text=True)
    assert not os.path.exists(target)
    (row,) = _rows(client.application, "trashed")
    assert row.undo_kind == "trash_batch"
    assert _undo(client, row.id).status_code == 200
    assert _read(target) == "old translation"


def test_retranslate_stops_when_the_old_target_cannot_be_trashed(client, media, monkeypatch):
    import services.trash_actions as ta

    item_id, target = _retranslate_setup(client, media)
    monkeypatch.setattr(ta.TrashBatch, "move", lambda self, path: "disk full")

    with patch("db.jobs.create_job") as create_job:
        resp = client.post(f"/api/v1/retranslate/{item_id}")

    assert resp.status_code == 409
    assert _read(target) == "old translation"
    create_job.assert_not_called()


def test_service_retranslate_keeps_the_target_when_it_cannot_be_trashed(client, media, monkeypatch):
    import services.trash_actions as ta

    item_id, target = _retranslate_setup(client, media)
    monkeypatch.setattr(ta.TrashBatch, "move", lambda self, path: "disk full")
    from services import retranslation

    with client.application.app_context(), patch("db.jobs.create_job") as create_job:
        assert retranslation.retranslate_item(item_id) is None

    assert _read(target) == "old translation"
    create_job.assert_not_called()


# ── repair ───────────────────────────────────────────────────────────────────


def _repair_candidate(path: str):
    from services.repair.runner import RepairCandidate

    return RepairCandidate(
        file_path=path,
        language="de",
        fmt="srt",
        original_hash="x",
        provider="opensubtitles",
        subtitle_id="1",
    )


def test_repair_keeps_the_damaged_file_and_the_row_undoes(client, media):
    from services.repair import runner

    sidecar = _write(os.path.join(media, "Show - S01E01.de.srt"), "damaged")
    with (
        client.application.app_context(),
        patch.object(runner, "obtain_original", return_value=(b"original", "provider")),
        patch.object(runner, "_record_repair"),
        patch.object(runner, "_still_damaged", return_value=0),
    ):
        outcome = _repair_with_gates_open(runner, _repair_candidate(sidecar))

    assert outcome.status == "repaired", outcome
    assert _read(sidecar) == "repaired"
    (row,) = _rows(client.application, "repaired")
    assert row.undo_kind == "sub_bak"
    assert _undo(client, row.id).status_code == 200
    assert _read(sidecar) == "damaged"


def test_repair_writes_nothing_without_a_backup(client, media, monkeypatch):
    from services.repair import runner

    sidecar = _write(os.path.join(media, "Show - S01E01.de.srt"), "damaged")
    import services.subtitle_versions as sv

    monkeypatch.setattr(sv, "_free_bytes", lambda _p: 10)
    with (
        client.application.app_context(),
        patch.object(runner, "obtain_original", return_value=(b"original", "provider")),
        patch.object(runner, "_record_repair"),
        patch.object(runner, "_still_damaged", return_value=0),
    ):
        outcome = _repair_with_gates_open(runner, _repair_candidate(sidecar))

    assert outcome.status == "error"
    assert _read(sidecar) == "damaged"


def _repair_with_gates_open(runner, candidate):
    """Run repair_one with its provenance gates passed (they have their own tests)."""
    with patch.object(runner, "restore_subtitle", return_value=b"repaired"):
        return runner.repair_one(candidate)


# ── combine ──────────────────────────────────────────────────────────────────


def test_combine_over_an_existing_file_keeps_it_and_the_row_undoes(client, media):
    from services import combine_service

    video = _write(os.path.join(media, "Show - S01E01.mkv"), "video")
    out = combine_service.build_combined_path(video, ["de", "en"], "srt")
    _write(out, "old combined")
    with (
        client.application.app_context(),
        patch.object(combine_service, "resolve_combine_sources", return_value=([{}, {}], [])),
        patch.object(combine_service, "combine_subtitles", return_value=b"new combined"),
    ):
        combine_service.combine_for_video(
            video, ["de", "en"], "srt", None, [os.path.dirname(media)]
        )

    assert _read(out) == "new combined"
    (row,) = [r for r in _rows(client.application, "combined") if r.undo_kind]
    assert row.undo_kind == "sub_bak"
    assert _undo(client, row.id).status_code == 200
    assert _read(out) == "old combined"


def test_combine_leaves_the_old_file_when_it_cannot_be_backed_up(client, media, monkeypatch):
    from services import combine_service
    from services.combine_service import CombineError

    video = _write(os.path.join(media, "Show - S01E01.mkv"), "video")
    out = combine_service.build_combined_path(video, ["de", "en"], "srt")
    _write(out, "old combined")
    import services.subtitle_versions as sv

    monkeypatch.setattr(sv, "_free_bytes", lambda _p: 10)
    with (
        client.application.app_context(),
        patch.object(combine_service, "resolve_combine_sources", return_value=([{}, {}], [])),
        patch.object(combine_service, "combine_subtitles", return_value=b"new combined"),
        pytest.raises(CombineError),
    ):
        combine_service.combine_for_video(
            video, ["de", "en"], "srt", None, [os.path.dirname(media)]
        )

    assert _read(out) == "old combined"
