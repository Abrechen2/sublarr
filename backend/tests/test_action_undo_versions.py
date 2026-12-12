"""Undo of a ``sub_bak`` row that points at a version (docs/ACTION_LOG.md).

Two changes to one sidecar, each recorded with the backup taken right before
it: undoing the second restores the state after the first, and the first
can then be undone too. Old single-slot and legacy sibling ``.bak`` rows keep
working.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

_V0 = "1\n00:00:01,000 --> 00:00:02,000\n[MUSIC] Hallo\n"
_V1 = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
_V2 = "1\n00:00:01,000 --> 00:00:02,000\nHallo!\n"


@pytest.fixture
def media(client, temp_dir, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", temp_dir)
    from config import reload_settings

    reload_settings()
    show = os.path.join(temp_dir, "Show", "Season 01")
    os.makedirs(show)
    return show


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _change(client, sidecar: str, text: str) -> int:
    """Back up, write ``text``, record the row like a writer does."""
    from services.action_log import record_action
    from services.subtitle_versions import backup_before_change

    ref = backup_before_change(sidecar)
    _write(sidecar, text)
    with client.application.app_context():
        row_id = record_action(
            "edited",
            trigger="manual",
            file_path=sidecar,
            undo_kind="sub_bak",
            undo_ref=ref,
            undo_expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    assert row_id is not None
    return row_id


def test_undo_restores_the_version_of_the_row_not_the_oldest(client, media):
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _V0)
    first = _change(client, sidecar, _V1)
    second = _change(client, sidecar, _V2)

    resp = client.post(f"/api/v1/activity/{second}/undo")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _read(sidecar) == _V1

    resp = client.post(f"/api/v1/activity/{first}/undo")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _read(sidecar) == _V0


def test_undo_of_an_older_row_refuses_while_a_newer_change_stands(client, media):
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _V0)
    first = _change(client, sidecar, _V1)
    _change(client, sidecar, _V2)

    resp = client.post(f"/api/v1/activity/{first}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert _read(sidecar) == _V2


def test_undo_refuses_a_pruned_version(client, media):
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _V0)
    _change(client, sidecar, _V1)
    second = _change(client, sidecar, _V2)
    from db.models.activity import ActivityLog
    from extensions import db

    with client.application.app_context():
        os.remove(db.session.get(ActivityLog, second).undo_ref)

    resp = client.post(f"/api/v1/activity/{second}/undo")

    assert resp.status_code == 410
    assert resp.get_json()["code"] == "backup_missing"
    assert _read(sidecar) == _V2


def test_undo_refuses_a_version_of_another_file(client, media):
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    other = os.path.join(media, "Show - S01E02.de.srt")
    _write(sidecar, _V0)
    _write(other, _V0)
    _change(client, other, _V1)
    from services.subtitle_versions import backup_before_change

    foreign_ref = backup_before_change(other)  # holds _V1 of the other file
    _write(sidecar, _V2)
    from services.action_log import record_action

    with client.application.app_context():
        row_id = record_action(
            "edited", trigger="manual", file_path=sidecar, undo_kind="sub_bak", undo_ref=foreign_ref
        )

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "invalid_ref"
    assert _read(sidecar) == _V2


def test_a_legacy_sibling_bak_row_still_undoes(client, media):
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    legacy = os.path.join(media, "Show - S01E01.de.bak.srt")
    _write(legacy, _V0)
    _write(sidecar, _V1)
    from services.action_log import record_action

    with client.application.app_context():
        row_id = record_action(
            "hi_removed", trigger="manual", file_path=sidecar, undo_kind="sub_bak", undo_ref=legacy
        )

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _read(sidecar) == _V0


def test_a_backup_of_an_old_sidecar_still_offers_undo(client, media, monkeypatch):
    """The expiry counts from the backup's stamp, not from the old file's mtime.

    A version keeps the mtime of the state it holds. Counting retention from
    that mtime put the expiry of a 60-day-old subtitle in the past, so the
    history refused to undo a change made minutes ago.
    """
    from services.action_log_undo import sub_bak_undo
    from services.subtitle_versions import backup_before_change

    monkeypatch.setattr("services.action_log_undo._retention_days", lambda _setting: 30)
    sidecar = os.path.join(media, "Show - S01E01.de.srt")
    _write(sidecar, _V0)
    backup_before_change(sidecar)  # the single original slot
    _write(sidecar, _V1)
    sixty_days_ago = (datetime.now(UTC) - timedelta(days=60)).timestamp()
    os.utime(sidecar, (sixty_days_ago, sixty_days_ago))

    ref = backup_before_change(sidecar)  # a version, which keeps that old mtime
    assert os.path.getmtime(ref) < datetime.now(UTC).timestamp() - 50 * 86400  # the trap

    expires = sub_bak_undo(ref)["undo_expires_at"]

    assert expires > datetime.now(UTC) + timedelta(days=29)
