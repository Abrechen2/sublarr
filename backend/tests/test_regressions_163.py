"""Sublarr #163. Run with pytest under backend/tests in a disposable copy.

All examples use the repository's temporary fixtures and invented titles.
The assertions describe the desired behaviour. Failures are intentional on
the reviewed versions until the corresponding regressions have been fixed.
"""

import errno
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from db.models.cleanup import SubtitleHash
from db.models.providers import SidecarOrigin
from extensions import db
from services import suspect_sidecars
from services.language_agreement_audit import _evidence_for
from services.sidecar_move import move_without_overwrite
from services.synopsis_witness import SynopsisWitness
from services.wrong_episode_audit import requeue_findings, scan_wrong_episodes
from tests import test_synopsis_witness as synopsis
from tests import test_wrong_episode_move as moves
from tests.test_wrong_episode_move import library, moved  # noqa: F401


def test_new_destination_on_share_without_hardlinks(tmp_path, monkeypatch):
    """Simulate another writer winning immediately before the fallback rename."""
    src, dst = tmp_path / "source.de.ass", tmp_path / "target.de.ass"
    src.write_bytes(b"old")
    original_rename = os.rename
    observed = []

    def no_links(*args, **kwargs):
        raise OSError(errno.EOPNOTSUPP, "no hard links on this share")

    def concurrent_write(source, target, *args, **kwargs):
        if Path(target) == dst:
            with dst.open("xb") as writer:
                writer.write(b"new")
                observed.append(True)
        return original_rename(source, target, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(os, "link", no_links)
        mp.setattr(os, "rename", concurrent_write)
        # A safe fallback can also succeed directly via exclusive creation.
        moved_ok = move_without_overwrite(str(src), str(dst))
    if observed:
        assert dst.read_bytes() == b"new" and not moved_ok
    elif moved_ok:
        assert dst.read_bytes() == b"old" and not src.exists()
    if not moved_ok:
        assert src.read_bytes() == b"old"


def test_undo_survives_full_wanted_scan(client, moved):  # noqa: F811
    row_id, destination, original = moved
    response = client.post(f"/api/v1/activity/{row_id}/undo")
    assert response.status_code == 200
    assert Path(original).exists() and not Path(destination).exists()
    with client.application.app_context(), patch("services.suspect_sidecars._notify"):
        suspect_sidecars.invalidate_cache()
        # This is the quarantine phase of a full scan, without contacting any server.
        removed = suspect_sidecars.trash_quarantined_on_disk()
        assert removed == 0 and Path(original).exists()


def test_never_move_to_another_series(library):  # noqa: F811
    folder, _ = library
    moves._episode(folder, "Show - S01E05", release=moves.RELEASE)
    moves._episode(folder, "Unrelated - S01E06", sidecar=False)
    findings = moves._finding()
    requeue_findings(findings)
    assert not (folder / "Unrelated - S01E06.de.ass").exists()


def test_replacement_between_scan_and_repair_is_preserved(library):  # noqa: F811
    folder, _ = library
    moves._episode(folder, "Show - S01E05", release=moves.RELEASE)
    moves._episode(folder, "Show - S01E06", sidecar=False)
    findings = moves._finding()
    sidecar = Path(findings[0].sidecar)
    replacement = moves.ASS.replace("Hallo", "Replacement")
    sidecar.write_text(replacement)
    later = sidecar.stat().st_mtime + 3600
    os.utime(sidecar, (later, later))
    assert [f.unverified for f in scan_wrong_episodes()] == [True]  # A fresh check sees the write.
    assert requeue_findings(findings) == 0
    assert sidecar.read_text() == replacement


def test_synopsis_does_not_blame_a_correct_second_copy(tmp_path):
    """Two editions of the same episode can carry different dialogue."""
    video = synopsis._write(tmp_path, 2, synopsis.LINES[2])
    synopsis._write(tmp_path, 1, synopsis.LINES[1])
    synopsis._write(tmp_path, 3, synopsis.LINES[3])
    other = tmp_path / "edition"
    other.mkdir()
    synopsis._write(other, 2, synopsis.LINES[3])
    for path in other.iterdir():
        path.rename(tmp_path / ("Z-" + path.name))
    witness = SynopsisWitness(synopsis._Overviews(synopsis.OVERVIEWS))
    result = _evidence_for(video, None, witness=witness)
    assert result.sidecars
    assert not result.verdicts


def test_old_resync_cannot_disable_a_newer_download_hash(library):  # noqa: F811
    folder, _ = library
    video = moves._episode(folder, "Show - S01E05", release=moves.RELEASE)
    path = Path(video).with_suffix(".de.ass")
    now = datetime.now(UTC)
    db.session.add(
        SidecarOrigin(
            video_path=video,
            language="de",
            origin="resync",
            recorded_at=now - timedelta(days=1),
        )
    )
    db.session.add(
        SubtitleHash(
            file_path=str(path),
            content_hash="x",
            file_size=path.stat().st_size,
            format="ass",
            language="de",
            last_scanned=now,
            download_output_sha=suspect_sidecars._file_digest(str(path)),
        )
    )
    db.session.commit()
    assert len(scan_wrong_episodes()) == 1
    path.write_text(moves.ASS.replace("Hallo", "Other"))
    assert scan_wrong_episodes() == []
