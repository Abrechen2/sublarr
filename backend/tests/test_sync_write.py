"""Integration boundaries shared by the sync engines and the dry run."""

import random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pysubs2
import pytest


@pytest.mark.parametrize("failure", ["changed", "bad_backup", "empty", "ok"])
def test_verify_before_commit(tmp_path, failure):
    from services.subtitle_versions import backup_before_change
    from services.sync_write import commit_sync

    source = tmp_path / "test.de.srt"
    result = tmp_path / "out.srt"
    first = b"1\n00:00:01,000 --> 00:00:02,000\nHi\n"
    second = first.replace(b"01,", b"00,")
    new = second.replace(b"02,", b"03,")
    source.write_bytes(first)
    bak = backup_before_change(str(source))
    source.write_bytes(second)
    result.write_bytes(new)
    if failure == "ok":
        commit_sync(str(source), str(result), second)
        assert source.read_bytes() == new
        assert Path(bak).read_bytes() == first
        from services.subtitle_versions import list_versions

        assert Path(list_versions(str(source))[0]).read_bytes() == second
        return
    if failure == "empty":
        result.write_bytes(b"")
    with (
        patch("services.subtitle_versions.backup_before_change", return_value=bak),
        pytest.raises(RuntimeError),
    ):
        commit_sync(str(source), str(result), first if failure == "changed" else second)
    assert source.read_bytes() == second


@pytest.mark.parametrize("caller", ["service", "engine", "preview"])
def test_cut_at_one_quarter_blocks_constant_shift_even_at_unit_scale(tmp_path, caller):
    from services import sync_preview, video_sync
    from services.sync_engines.ffsubsync_engine import FfsubsyncEngine

    rng = random.Random(523)
    doc = pysubs2.SSAFile()
    ms = 10000
    ref = np.zeros(90000, dtype=np.uint8)
    for i in range(160):
        ms += rng.randrange(2000, 6000)
        ref[ms // 10 : ms // 10 + 120] = 1
        start = ms + (6000 if i >= 40 else 0)
        doc.append(pysubs2.SSAEvent(start=start, end=start + 1200, text=f"First dialogue {i}"))
    video = tmp_path / "show.mkv"
    video.touch()
    original = doc.to_string("srt").encode()
    sub = tmp_path / "show.de.srt"
    sub.write_bytes(original)

    def fake_run(cmd, **kwargs):
        if "--serialize-speech" in cmd:
            link = Path(cmd[cmd.index("ffsubsync") + 1])
            assert link.resolve() == video and link.parent != tmp_path
            np.savez(link.with_suffix(".npz"), speech=ref)
        return SimpleNamespace(
            returncode=0, stderr="offset seconds: -6.0\nframerate scale factor: 1.000", stdout=""
        )

    with (
        patch("services.video_sync.subprocess.run", side_effect=fake_run),
        patch("services.video_sync.shutil.which", return_value="ffsubsync"),
        patch("subtitle_plausibility.file_overruns_video", return_value=None),
    ):
        if caller == "engine":
            r = FfsubsyncEngine().sync(str(sub), str(video))
            assert not r.ok and "cut" in r.reason
        else:
            fn = (
                video_sync.sync_with_ffsubsync
                if caller == "service"
                else sync_preview._run_ffsubsync_preview
            )
            with pytest.raises(video_sync.SyncSanityThresholdError, match="cut"):
                fn(str(sub), str(video))
    assert sub.read_bytes() == original
    assert not list(tmp_path.glob("*.npz"))


def test_alass_engine_never_writes_directly_or_over_a_new_edit(tmp_path):
    from services.sync_engines.alass_engine import AlassEngine

    s = tmp_path / "a.de.srt"
    ref = tmp_path / "a.en.srt"
    ref.write_text("sample")
    s.write_text("original")

    def fake_run(cmd, **kwargs):
        s.write_text("edited")
        Path(cmd[-1]).write_text("synced")
        return SimpleNamespace(returncode=0)

    with (
        patch("services.sync_engines.alass_engine.shutil.which", return_value="alass"),
        patch("services.sync_engines.alass_engine.subprocess.run", side_effect=fake_run),
    ):
        assert not AlassEngine().sync(str(s), str(ref)).ok
    assert s.read_text() == "edited"


def test_negative_first_cue_is_not_saved_as_zero(tmp_path):
    from services.video_sync import shift_original_into

    source = tmp_path / "a.de.srt"
    source.write_text("1\n00:00:01,000 --> 00:00:03,000\nOpening\n")
    output = tmp_path / "out.srt"
    assert not shift_original_into(str(source), str(output), -6000)
    assert not output.exists()


@pytest.mark.parametrize("bad", ["NOT A SUBTITLE", "Dialogue", "Lost second line"])
def test_invalid_or_short_output_is_not_publishable(tmp_path, bad):
    from services.sync_write import commit_sync

    source = tmp_path / "a.de.srt"
    result = tmp_path / "out.srt"
    first = "1\n00:00:01,000 --> 00:00:03,000\nDialogue\n\n"
    original = first + "2\n00:00:06,000 --> 00:00:08,000\nSecond line\n"
    source.write_text(original)
    result.write_text(
        {"Dialogue": first, "Lost second line": original.replace("Second line", bad)}.get(bad, bad)
    )
    with pytest.raises(RuntimeError):
        commit_sync(str(source), str(result), original.encode())
    assert source.read_text() == original
