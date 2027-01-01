"""A regional or script variant is a track of its own, not a stale copy (Sublarr #171)."""

import os
from unittest.mock import patch

import pytest

from services import suspect_sidecars
from tests.test_wrong_episode_audit import ASS, _download, library  # noqa: F401


@pytest.mark.parametrize("sibling, kept", [("zh-hant", True), ("zho", False)])
@pytest.mark.parametrize("retire", ["retire_suspect_siblings", "retire_sparse_siblings"])
def test_only_another_spelling_is_retired(app_ctx, tmp_path, retire, sibling, kept):
    (tmp_path / "Show - S01E01.mkv").write_bytes(b"v")
    other, saved = tmp_path / f"Show - S01E01.{sibling}.srt", tmp_path / "Show - S01E01.zh.ass"
    other.write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n")
    saved.write_text(ASS)
    gone = []
    with (
        patch.object(suspect_sidecars, "_suspects", return_value=True),
        patch.object(
            suspect_sidecars,
            "_flagged_bytes",
            return_value=("digest", retire == "retire_sparse_siblings" and ""),
        ),
        patch.object(suspect_sidecars.auto_repair, "auto_repair_enabled", return_value=True),
        patch(
            "subtitle_dialogue.sparse_sidecar_reason",
            side_effect=lambda p, _v: "sparse" if p == str(other) else None,
        ),
        patch(
            "services.sidecar_trash.trash_batch",
            side_effect=lambda paths, **_k: gone.extend(paths) or paths,
        ),
        patch.object(
            suspect_sidecars, "_trash", side_effect=lambda paths, **_k: gone.extend(paths) or paths
        ),
    ):
        getattr(suspect_sidecars, retire)(str(saved), "zh")
    assert gone == ([] if kept else [str(other)])


def test_the_audit_never_blames_a_regional_file_for_the_plain_download(library):  # noqa: F811
    from services.wrong_episode_audit import scan_wrong_episodes

    video = _download(library, "Show - S02E05", "Show - S01E05")
    os.rename(video.replace(".mkv", ".de.ass"), video.replace(".mkv", ".de-at.ass"))
    assert scan_wrong_episodes() == []
