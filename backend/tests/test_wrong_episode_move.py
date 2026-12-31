"""A wrong-episode sidecar moves into the episode its release names (GitHub #270).

Season packs that count a two-part pilot as one episode shift every later file:
S01E05's sidecar is S01E06's subtitle while S01E06 has none. Trashing it loses
the only correct copy, so the requeue moves it, records the move with an undo
and still blocks the subtitle for the episode it left.
"""

import json
import os
from unittest.mock import patch

import pytest

from db.models.activity import ActivityLog
from db.models.providers import SubtitleDownload
from db.providers import record_subtitle_download
from extensions import db
from services import suspect_sidecars
from services.sidecar_move import move_without_overwrite
from services.wrong_episode_audit import requeue_findings, scan_wrong_episodes

ASS = (
    "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hallo\n"
)
RELEASE = "Show - S01E06 [WEB-DL 1080p]"


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    suspect_sidecars.invalidate_cache()
    with (
        patch("sonarr_client.get_sonarr_client", return_value=None),
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("services.suspect_sidecars.requeue_videos") as requeue,
    ):
        yield tmp_path, requeue
    suspect_sidecars.invalidate_cache()


def _episode(folder, name, *, release=None, sidecar=True):
    video = folder / f"{name}.mkv"
    video.touch()
    if sidecar:
        (folder / f"{name}.de.ass").write_text(ASS)
    if release:
        record_subtitle_download(
            "opensubtitles",
            f"os-{name}",
            "de",
            "ass",
            str(video),
            96,
            source="provider",
            score_breakdown={"year": 90, "episode": 30},
        )
        row = db.session.query(SubtitleDownload).filter_by(file_path=str(video)).one()
        row.decision_log_json = json.dumps(
            {"final": {"filename": f"{release}.srt", "release_info": release}}
        )
        db.session.commit()
    return str(video)


def _finding():
    findings = scan_wrong_episodes()
    assert len(findings) == 1
    return findings


def test_the_sidecar_moves_into_the_empty_episode_it_names(library):
    folder, requeue = library
    e5 = _episode(folder, "Show - S01E05", release=RELEASE)
    e6 = _episode(folder, "Show - S01E06", sidecar=False)

    findings = _finding()
    assert findings[0].named_episode == 6
    assert requeue_findings(findings) == 1

    assert not (folder / "Show - S01E05.de.ass").exists()
    assert (folder / "Show - S01E06.de.ass").read_text() == ASS
    requeue.assert_called_once_with([(e5, "de")])  # the episode it left searches again
    row = db.session.query(ActivityLog).filter_by(action="sidecar_moved").one()
    assert (row.undo_kind, row.undo_ref) == ("sidecar_move", str(folder / "Show - S01E05.de.ass"))
    assert row.file_path == str(folder / "Show - S01E06.de.ass")
    assert e6  # the destination video was never touched


def test_a_subtitle_the_episode_already_has_in_another_format_keeps_the_trash_path(library):
    folder, _ = library
    _episode(folder, "Show - S01E05", release=RELEASE)
    _episode(folder, "Show - S01E06", sidecar=False)
    (folder / "Show - S01E06.de.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHallo\n")

    assert requeue_findings(_finding()) == 1

    assert not (folder / "Show - S01E05.de.ass").exists()
    assert not (folder / "Show - S01E06.de.ass").exists()  # nothing was overwritten or added
    assert (folder / "Show - S01E06.de.srt").exists()
    assert db.session.query(ActivityLog).filter_by(action="sidecar_moved").count() == 0


def test_a_release_naming_another_season_is_trashed(library):
    folder, _ = library
    _episode(folder, "Show - S02E05", release="Show - S01E02 [WEB-DL 1080p]")
    _episode(folder, "Show - S02E06", sidecar=False)

    findings = _finding()
    assert findings[0].named_episode is None  # S01E02 is not an episode of season 2
    assert requeue_findings(findings) == 1

    assert not (folder / "Show - S02E06.de.ass").exists()
    assert not (folder / "Show - S02E05.de.ass").exists()


def test_without_a_video_for_the_named_episode_the_sidecar_is_trashed(library):
    folder, _ = library
    _episode(folder, "Show - S01E05", release=RELEASE)

    assert requeue_findings(_finding()) == 1

    assert not (folder / "Show - S01E05.de.ass").exists()
    assert db.session.query(ActivityLog).filter_by(action="sidecar_moved").count() == 0


def test_two_videos_for_the_named_episode_are_ambiguous(library):
    folder, _ = library
    _episode(folder, "Show - S01E05", release=RELEASE)
    _episode(folder, "Show - S01E06", sidecar=False)
    _episode(folder, "Show - S01E06 [Director's Cut]", sidecar=False)

    requeue_findings(_finding())

    assert not list(folder.glob("*S01E06*.de.ass"))


def test_a_name_taken_in_the_meantime_is_never_overwritten(tmp_path):
    source = tmp_path / "a.de.ass"
    taken = tmp_path / "b.de.ass"
    source.write_text("source")
    taken.write_text("newer")

    assert move_without_overwrite(str(source), str(taken)) is False

    assert source.read_text() == "source"
    assert taken.read_text() == "newer"


def test_the_move_is_blocked_for_the_episode_it_left(library):
    from db.models.core import BlacklistEntry

    folder, _ = library
    _episode(folder, "Show - S01E05", release=RELEASE)
    _episode(folder, "Show - S01E06", sidecar=False)

    requeue_findings(_finding())

    entry = db.session.query(BlacklistEntry).one()
    assert (entry.provider_name, entry.subtitle_id) == ("opensubtitles", "os-Show - S01E05")
    assert str(folder / "Show - S01E05.de.ass") in entry.file_path


# ── undo ─────────────────────────────────────────────────────


@pytest.fixture
def moved(client, temp_dir, monkeypatch):
    """A real move recorded by the audit; returns (row id, moved path, original path)."""
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", temp_dir)
    from pathlib import Path

    from config import reload_settings

    reload_settings()
    folder = Path(temp_dir) / "Show" / "Season 01"
    folder.mkdir(parents=True)
    with (
        client.application.app_context(),
        patch("sonarr_client.get_sonarr_client", return_value=None),
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("services.suspect_sidecars.requeue_videos"),
    ):
        _episode(folder, "Show - S01E05", release=RELEASE)
        _episode(folder, "Show - S01E06", sidecar=False)
        assert requeue_findings(scan_wrong_episodes()) == 1
        row = db.session.query(ActivityLog).filter_by(action="sidecar_moved").one()
        return row.id, str(folder / "Show - S01E06.de.ass"), str(folder / "Show - S01E05.de.ass")


def test_undo_moves_the_file_back(client, moved):
    row_id, destination, original = moved

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 200, resp.get_json()
    assert os.path.exists(original) and not os.path.exists(destination)


def test_undo_refuses_when_the_moved_file_changed(client, moved):
    row_id, destination, original = moved
    with open(destination, "a", encoding="utf-8") as fh:
        fh.write("Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,Neu\n")

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "changed_since"
    assert os.path.exists(destination) and not os.path.exists(original)


def test_undo_refuses_when_the_original_place_is_taken(client, moved):
    row_id, destination, original = moved
    with open(original, "w", encoding="utf-8") as fh:
        fh.write(ASS)

    resp = client.post(f"/api/v1/activity/{row_id}/undo")

    assert resp.status_code == 409
    assert resp.get_json()["code"] == "target_occupied"
    assert os.path.exists(destination)


def test_a_file_replaced_after_the_scan_is_neither_trashed_nor_blocked(library):
    from db.models.core import BlacklistEntry

    folder, _ = library
    _episode(folder, "Show - S01E05", release=RELEASE)  # no video for E06: the trash path
    findings = _finding()
    sidecar = folder / "Show - S01E05.de.ass"
    sidecar.write_text(ASS.replace("Hallo", "Replacement"))

    assert requeue_findings(findings) == 0

    assert sidecar.exists() and "Replacement" in sidecar.read_text()
    assert db.session.query(BlacklistEntry).count() == 0
