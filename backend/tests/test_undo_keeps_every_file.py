"""Undo and restore never lose a file, never lie and never act on the wrong one (#171)."""

import errno
import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from db.models.activity import ActivityLog
from db.models.core import BlacklistEntry
from extensions import db
from services import suspect_sidecars, wrong_episode_audit
from services.subtitle_versions import list_versions
from subtitle_filename import find_existing_bak
from tests.file_faults import (
    run_and_crash,
    saved_just_before_it_is_taken,
    share_refuses_deletes,
    share_without_links,
)
from tests.test_action_undo_files import media  # noqa: F401 — fixture
from tests.test_action_undo_versions import _change
from tests.test_wrong_episode_move import ASS, RELEASE, _episode, _finding
from utils.file_revision import file_sha256


def _undo(client, row_id):
    return client.post(f"/api/v1/activity/{row_id}/undo")


def _preflight(client, row_id):
    return client.get(f"/api/v1/activity/{row_id}/undo").get_json()


def _row(client, action):
    with client.application.app_context():
        db.session.expire_all()
        return db.session.query(ActivityLog).filter_by(action=action).one()


@pytest.fixture
def no_arr():
    with (
        patch("sonarr_client.get_sonarr_client", return_value=None),
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("services.suspect_sidecars._notify"),
    ):
        suspect_sidecars.invalidate_cache()
        yield
    suspect_sidecars.invalidate_cache()


@pytest.fixture
def moved(client, media, no_arr):  # noqa: F811
    """E05's download was moved to E06: ``(row id, new place, old place)``."""
    folder = Path(media)
    with client.application.app_context():
        _episode(folder, "Show - S01E05", release=RELEASE)
        _episode(folder, "Show - S01E06", sidecar=False)
        with patch("services.suspect_sidecars.requeue_videos"):
            assert wrong_episode_audit.requeue_findings(_finding()) == 1
    row = _row(client, "sidecar_moved")
    assert row.status == "success"
    return row.id, Path(row.file_path), Path(row.undo_ref)


def _full_scan(client):
    from services.wanted_scanner_core import WantedScanner

    with client.application.app_context():
        db.session.remove()
        suspect_sidecars.invalidate_cache()
        assert "error" not in WantedScanner().force_full_scan()


# ── moved subtitles ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("links", [True, False], ids=["links", "no_links"])
def test_undo_of_a_move_keeps_a_download_saved_meanwhile(client, moved, links):
    row_id, new_place, _old = moved
    with saved_just_before_it_is_taken(new_place, b"new download"):
        if links:
            _undo(client, row_id)
        else:
            with share_without_links():
                _undo(client, row_id)
    assert new_place.exists() and new_place.read_bytes() == b"new download"


def test_undo_on_a_share_that_refuses_deletes_leaves_one_active_file(client, moved):
    row_id, new_place, old_place = moved
    with share_refuses_deletes(new_place.parent):
        answer = _undo(client, row_id)
    assert [p for p in (new_place, old_place) if p.exists()] == [
        old_place if answer.status_code == 200 else new_place
    ]


def test_undo_of_a_move_refuses_when_the_old_video_was_renamed(client, moved):
    row_id, new_place, old_place = moved
    video = old_place.with_name("Show - S01E05.mkv")
    video.rename(video.with_name("Show - S01E05 REPACK.mkv"))

    assert _preflight(client, row_id)["code"] == "video_missing"
    answer = _undo(client, row_id)

    assert answer.status_code == 409
    assert new_place.exists() and not old_place.exists()


def test_a_moved_subtitle_does_not_inherit_the_old_download_of_its_new_episode(
    client,
    media,  # noqa: F811
    no_arr,
):
    from services.trash_actions import TrashBatch

    folder = Path(media)
    with client.application.app_context(), patch("services.suspect_sidecars.requeue_videos"):
        _episode(folder, "Show - S01E06", release="Show - S01E07 [WEB-DL 1080p]")
        _episode(folder, "Show - S01E07", sidecar=False)
        # E06 once had a download naming E07. It is gone, its record is not.
        batch = TrashBatch(str(folder))
        assert batch.move(str(folder / "Show - S01E06.de.ass")) is None
        batch.close()
        _episode(folder, "Show - S01E05", release=RELEASE)
        assert wrong_episode_audit.requeue_findings(_finding()) == 1

        suspect_sidecars.invalidate_cache()
        findings = wrong_episode_audit.scan_wrong_episodes()
        assert wrong_episode_audit.requeue_findings(findings) == 0
    assert (folder / "Show - S01E06.de.ass").read_text() == ASS
    assert not (folder / "Show - S01E07.de.ass").exists()


def test_a_subtitle_is_not_moved_when_its_undo_cannot_be_recorded(client, media, no_arr):  # noqa: F811
    folder = Path(media)
    with client.application.app_context(), patch("services.suspect_sidecars.requeue_videos"):
        _episode(folder, "Show - S01E05", release=RELEASE)
        _episode(folder, "Show - S01E06", sidecar=False)
        findings = _finding()
        with patch(
            "db.repositories.activity.ActivityLogRepository.insert",
            side_effect=OSError("database unavailable"),
        ):
            assert wrong_episode_audit.requeue_findings(findings) == 0
        # Nothing was done, so nothing is blocked and the finding is still there.
        assert db.session.query(BlacklistEntry).count() == 0
        suspect_sidecars.invalidate_cache()
        assert len(wrong_episode_audit.scan_wrong_episodes()) == 1
    _full_scan(client)
    assert not (folder / "Show - S01E06.de.ass").exists()
    assert (folder / "Show - S01E05.de.ass").read_text() == ASS
    assert client.get("/api/v1/trash").get_json()["sidecar_batches"] == []


@pytest.mark.parametrize("beneath", [".keep", "Show - S01E05.de.ass", "Show - S01E06.de.ass"])
def test_a_pending_move_is_not_judged_while_the_share_is_missing(client, moved, beneath):
    from services.sidecar_move import settle_pending_moves

    row_id, new_place, _old_place = moved
    folder = new_place.parent
    with client.application.app_context():
        row = db.session.get(ActivityLog, row_id)
        row.status = "pending"
        details = json.loads(row.details_json)
        details["_owner"] = {**details["_owner"], "started": "an earlier process"}
        row.details_json = json.dumps(details)
        db.session.commit()
        away = folder.with_name("away")
        folder.rename(away)
        folder.mkdir()
        (folder / beneath).write_text("somebody else's")
        settle_pending_moves()
        db.session.expire_all()
        assert db.session.get(ActivityLog, row_id).status == "pending"
        shutil.rmtree(folder)
        away.rename(folder)
        settle_pending_moves()
        db.session.expire_all()
        assert db.session.get(ActivityLog, row_id).status == "success"


@pytest.mark.parametrize("arrived", [True, False])
def test_a_move_left_pending_by_a_crash_gets_its_real_outcome(client, moved, arrived):
    row_id, new_place, old_place = moved
    with client.application.app_context():
        row = db.session.get(ActivityLog, row_id)
        row.status = "pending"
        details = json.loads(row.details_json)
        details["_owner"] = {**details["_owner"], "started": "an earlier process"}
        row.details_json = json.dumps(details)
        db.session.commit()
    if not arrived:
        new_place.rename(old_place)

    check = _preflight(client, row_id)

    with client.application.app_context():
        db.session.expire_all()
        row = db.session.get(ActivityLog, row_id)
        assert (row.status if row else None) == ("success" if arrived else None)
    assert check["available"] is arrived
    assert arrived or check["code"] == "not_found"


def test_undo_finishes_when_the_file_is_back_already(client, moved):
    row_id, new_place, old_place = moved
    new_place.rename(old_place)  # an undo that died before it was noted
    assert _undo(client, row_id).status_code == 200
    assert _preflight(client, row_id)["code"] == "already_undone"
    _full_scan(client)
    assert old_place.read_text() == ASS


# ── versions and the single backup ───────────────────────────────────────────


@pytest.fixture
def sidecar(media):  # noqa: F811
    path = Path(media) / "Show - S01E01.de.ass"
    path.write_text(ASS)
    return path


def test_undo_of_a_change_keeps_an_edit_saved_meanwhile(client, sidecar):
    _change(client, str(sidecar), "first")
    row_id = _change(client, str(sidecar), "second")
    with saved_just_before_it_is_taken(sidecar, b"external edit"):
        assert _undo(client, row_id).status_code >= 400
    assert sidecar.read_text() == "external edit"


def test_every_recorded_change_can_be_undone_in_turn(client, sidecar):
    rows = [_change(client, str(sidecar), f"edit {n}") for n in range(4)]
    assert [_undo(client, row).status_code for row in reversed(rows)] == [200] * 4
    assert sidecar.read_text() == ASS


def test_a_failed_undo_costs_no_version(client, sidecar):
    rows = [_change(client, str(sidecar), f"edit {n}") for n in range(4)]
    before = list_versions(str(sidecar))
    with saved_just_before_it_is_taken(sidecar, b"external edit"):
        assert _undo(client, rows[-1]).status_code == 500
    assert set(before) <= set(list_versions(str(sidecar)))


_SWAP = """
from services.subtitle_restore import restore_from_bak
restore_from_bak(sys.argv[1])
"""


def test_a_backup_swap_killed_at_any_step_keeps_both_files(client, sidecar):
    row_id = _change(client, str(sidecar), "last edit")
    backup = Path(find_existing_bak(str(sidecar)))
    start = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (sidecar, backup)}
    for step in range(1, 40):
        for path, (data, mtime) in start.items():
            path.write_bytes(data)
            os.utime(path, ns=(mtime, mtime))
        crashed = run_and_crash(_SWAP, sidecar, before_call=step)
        if not crashed:
            break
        again = _undo(client, row_id)
        assert again.status_code == 200, (step, again.get_json())
        assert sidecar.read_text() == ASS, step
        kept = [find_existing_bak(str(sidecar)), *list_versions(str(sidecar))]
        assert "last edit" in [Path(p).read_text() for p in kept if p], step
        # Back to the start for the next step.
        with client.application.app_context():
            db.session.get(ActivityLog, row_id).undone_at = None
            db.session.commit()
        for path in filter(None, kept):
            os.unlink(path)
    assert step > 4 and not crashed


# ── health fixes ─────────────────────────────────────────────────────────────


def test_a_rolled_back_health_fix_survives_the_next_scan(client, media, no_arr):  # noqa: F811
    from services.subtitle_health.fixers import trash_sidecar

    with client.application.app_context():
        video = _episode(Path(media), "Show - S01E05", release=RELEASE)
        path = str(Path(media) / "Show - S01E05.de.ass")
        suspect_sidecars._blacklist_for(
            "opensubtitles", "x", "de", path, video, "test", expected_sha256=file_sha256(path)
        )
        suspect_sidecars.invalidate_cache()
        assert trash_sidecar.apply(path)["changed"]
    assert _undo(client, _row(client, "health_fixed").id).status_code == 200
    _full_scan(client)
    assert Path(path).exists()


def test_undo_of_a_language_correction_refuses_a_second_main_track(client, sidecar):
    from services.subtitle_health.fixers import metadata_correction

    with client.application.app_context():
        fix = metadata_correction.apply_sidecar_rename(str(sidecar), new_lang="en")
    sidecar.with_suffix(".srt").write_text("a new German subtitle")

    assert _undo(client, _row(client, "health_fixed").id).status_code == 409
    rollback = client.post(f"/api/v1/subtitle-health/fixes/{fix['fix_id']}/rollback")
    assert rollback.status_code == 409
    assert not sidecar.exists() and Path(fix["new_path"]).exists()


@pytest.mark.parametrize("fixer", ["rename", "quarantine", "trash"])
def test_a_health_fix_without_a_record_moves_nothing(client, sidecar, fixer):
    from services.subtitle_health.fixers import (
        metadata_correction,
        quarantine_sidecar,
        trash_sidecar,
    )

    with (
        client.application.app_context(),
        patch("services.subtitle_health.store.record_fix", return_value=None),
    ):
        result = {
            "rename": lambda: metadata_correction.apply_sidecar_rename(str(sidecar), new_lang="en"),
            "quarantine": lambda: quarantine_sidecar.apply(str(sidecar)),
            "trash": lambda: trash_sidecar.apply(str(sidecar)),
        }[fixer]()
    assert result["changed"] is False
    assert sidecar.read_text() == ASS


def test_a_health_fix_whose_move_fails_leaves_no_record(client, sidecar):
    from services.subtitle_health.fixers import metadata_correction

    with client.application.app_context():
        with (
            patch("utils.atomic_write.os.rename", side_effect=PermissionError(errno.EACCES, "no")),
            pytest.raises(OSError),
        ):
            metadata_correction.apply_sidecar_rename(str(sidecar), new_lang="en")
        assert db.session.query(ActivityLog).filter_by(action="health_fixed").count() == 0
    assert sidecar.read_text() == ASS
