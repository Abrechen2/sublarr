"""Cross-version check for GitHub #272, using only a temporary SQLite library."""

import os
from pathlib import Path
from unittest.mock import patch

from services.wrong_episode_audit import requeue_findings, scan_wrong_episodes
from tests.test_wrong_episode_audit import ASS, _download, library  # noqa: F401


def test_requeue_never_trashes_a_later_external_replacement(library):  # noqa: F811
    video = _download(library, "Show - S01E05", "Show - S01E16 [WEB-DL 1080p]")
    assert len(scan_wrong_episodes()) == 1
    sidecar = Path(video).with_suffix(".de.ass")
    text = ASS.replace("Hallo", "Correct replacement")
    sidecar.write_text(text)
    later = sidecar.stat().st_mtime + 3600
    os.utime(sidecar, (later, later))
    findings = scan_wrong_episodes()
    with (
        patch("services.suspect_sidecars.requeue_videos"),
        patch("services.suspect_sidecars._notify"),
    ):
        count = requeue_findings(findings)
    assert sidecar.exists() and sidecar.read_text() == text
    assert count == 0 and findings == []
