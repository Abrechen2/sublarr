"""A move acts on the checked bytes only, and a crash never hides a file."""

import errno
import json
import os
import shutil
import threading
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.file_faults import (
    run_and_crash,
    saved_just_before_it_is_taken,
    share_of_kind,
    share_refuses_deletes,
    share_without_links,
)
from utils import move_journal
from utils.atomic_write import (
    atomic_write_bytes,
    move_no_replace,
    recover_interrupted_moves,
    remove_exact,
)

_SHARES = pytest.mark.parametrize("share", ["links", "no_links", "bare"])


@pytest.fixture
def journal(tmp_path, monkeypatch):
    folder = tmp_path / "journal"
    monkeypatch.setattr(move_journal, "_journal_dir", lambda: str(folder))
    return folder


@pytest.fixture
def library(tmp_path):
    folder = tmp_path / "library"
    folder.mkdir()
    return folder


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def _names(folder):
    """Without the temps of a killed write: those are swept by age."""
    return sorted(p.name for p in folder.iterdir() if not p.name.startswith(".sublarr-"))


def _hidden(folder):
    return [p for p in folder.iterdir() if p.name.startswith(".")]


@_SHARES
def test_a_file_saved_at_the_source_during_the_move_stays(library, journal, share):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(b"checked")
    with (
        share_of_kind(share),
        saved_just_before_it_is_taken(src, b"download"),
        pytest.raises(OSError),
    ):
        move_no_replace(str(src), str(dst), expected_sha256=_digest(b"checked"))
    assert src.read_bytes() == b"download"
    assert not dst.exists()
    assert _hidden(library) == []


def test_an_edit_saved_before_the_replacement_stays(library, journal):
    path = library / "a.srt"
    path.write_bytes(b"checked")
    with saved_just_before_it_is_taken(path, b"edit"), pytest.raises(OSError):
        atomic_write_bytes(str(path), b"ours", expected_sha256=_digest(b"checked"))
    assert path.read_bytes() == b"edit"
    assert _hidden(library) == []


def test_an_edit_saved_before_the_delete_stays(library, journal):
    path = library / "a.srt"
    path.write_bytes(b"checked")
    with saved_just_before_it_is_taken(path, b"edit"), pytest.raises(OSError):
        remove_exact(str(path), _digest(b"checked"))
    assert path.read_bytes() == b"edit"


def test_a_link_pointed_elsewhere_before_the_replacement_stays(library, journal):
    path, other = library / "a.srt", library / "other.srt"
    other.write_bytes(b"other")
    path.symlink_to(other)
    with pytest.raises(OSError):
        atomic_write_bytes(str(path), b"ours", expected_link="/somewhere/else.srt")
    assert os.readlink(path) == str(other)


def test_a_known_link_is_replaced_itself_without_hard_links(library, journal):
    path, other = library / "a.srt", library / "other.srt"
    other.write_bytes(b"other")
    path.symlink_to(other)
    with share_without_links():
        atomic_write_bytes(str(path), b"ours", expected_link=str(other))
    assert not path.is_symlink() and path.read_bytes() == b"ours"
    assert other.read_bytes() == b"other"


def test_a_share_that_refuses_deletes_never_shows_the_file_twice(library, journal):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(b"file")
    with share_refuses_deletes(library):
        move_no_replace(str(src), str(dst))
        assert not src.exists() and dst.read_bytes() == b"file"
    # The hidden second name goes as soon as the share allows it.
    assert recover_interrupted_moves() == 1
    assert [p.name for p in library.iterdir()] == ["b.srt"]
    assert list(journal.iterdir()) == []


def test_two_workers_moving_one_file_leave_one_file(library, journal):
    src = library / "a.srt"
    src.write_bytes(b"file")
    targets = [library / f"{n}.srt" for n in range(6)]
    start, errors = threading.Barrier(len(targets)), []

    def worker(target):
        start.wait(timeout=10)
        try:
            move_no_replace(str(src), str(target))
        except OSError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert [p.read_bytes() for p in targets if p.exists()] == [b"file"]
    assert len(errors) == len(targets) - 1
    assert not src.exists()


def _recover_later(folder):
    """Recover now, and once more when a file created by the crash counts as abandoned."""
    recover_interrupted_moves()
    for path in folder.rglob("*"):
        if path.is_file() and path.stat().st_size == 0:
            os.utime(path, (time.time() - 120,) * 2)
    recover_interrupted_moves()


_MOVE = """
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from utils.atomic_write import move_no_replace
move_no_replace(sys.argv[2], sys.argv[3], companions=((sys.argv[2] + ".q", sys.argv[3] + ".q"),))
"""
_SINGLE_MOVE = _MOVE.replace(', companions=((sys.argv[2] + ".q", sys.argv[3] + ".q"),)', "")
_REPLACE = """
from hashlib import sha256
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from utils.atomic_write import atomic_write_bytes
atomic_write_bytes(sys.argv[2], b"new", expected_sha256=sha256(b"old").hexdigest())
"""


def _crash_while_parked(journal, src, dst, share="links"):
    """Kill a move at the first step that leaves the file under its hidden name only."""
    step = 1
    while src.exists():
        assert run_and_crash(_SINGLE_MOVE, journal, src, dst, before_call=step, share=share)
        step += 1
    assert not dst.exists()


@_SHARES
def test_a_move_killed_at_any_step_is_finished_or_taken_back(library, journal, share):
    src, dst = library / "a.srt", library / "b.srt"
    for step in range(1, 90):
        for path in library.iterdir():
            path.unlink()
        src.write_bytes(b"file")
        Path(f"{src}.q").write_bytes(b"quality")
        crashed = run_and_crash(_MOVE, journal, src, dst, before_call=step, share=share)
        _recover_later(library)

        names = _names(library)
        assert names in (["a.srt", "a.srt.q"], ["b.srt", "b.srt.q"]), step
        assert {(library / n).read_bytes() for n in names} == {b"file", b"quality"}, step
        if not crashed:
            break
    assert step > 4 and not crashed


@_SHARES
def test_a_replacement_killed_at_any_step_leaves_one_whole_file(library, journal, share):
    path = library / "a.srt"
    for step in range(1, 90):
        path.write_bytes(b"old")
        crashed = run_and_crash(_REPLACE, journal, path, before_call=step, share=share)
        _recover_later(library)
        assert path.read_bytes() in (b"old", b"new"), step
        assert not [p for p in _hidden(library) if p.name.startswith(move_journal.PARK_PREFIX)]
        if not crashed:
            break
    assert step > 2 and not crashed


def test_a_file_whose_place_was_taken_after_a_crash_is_listed_in_the_trash(
    library, journal, monkeypatch
):
    from config import get_settings
    from services.sidecar_trash import open_entries, read_manifest

    monkeypatch.setattr(get_settings(), "media_path", str(library), raising=False)
    src, dst = library / "a.de.srt", library / "b.de.srt"
    src.write_bytes(b"file")
    _crash_while_parked(journal, src, dst)
    src.write_bytes(b"new download")

    recover_interrupted_moves()

    assert src.read_bytes() == b"new download"
    (batch,) = (library / ".sublarr_trash").iterdir()
    (entry,) = open_entries(read_manifest(str(batch)))
    assert entry["original"] == str(src)
    assert Path(entry["trashed"]).read_bytes() == b"file"


def test_a_move_another_container_may_still_run_is_left_alone(library, journal):
    parked = library / (move_journal.PARK_PREFIX + "0" * 32)
    parked.write_bytes(b"file")
    journal.mkdir()
    note = journal / "note.json"
    entry = {"src": str(library / "a.srt"), "parked": str(parked), "identity": _digest(b"file")}
    note.write_text(
        json.dumps(
            {
                "kind": "move",
                "owner": {"host": "other", "pid": 1, "started": "1"},
                "files": [{**entry, "dst": str(library / "b.srt")}],
            }
        )
    )
    assert recover_interrupted_moves() == 0 and parked.exists()

    long_ago = time.time() - 3600
    os.utime(note, (long_ago, long_ago))
    assert recover_interrupted_moves() == 1
    assert (library / "a.srt").read_bytes() == b"file" and not parked.exists()


def test_nothing_moves_when_the_note_cannot_be_written(library, tmp_path, monkeypatch):
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder")
    monkeypatch.setattr(move_journal, "_journal_dir", lambda: str(blocked / "moves"))
    src = library / "a.srt"
    src.write_bytes(b"file")
    with pytest.raises(OSError):
        move_no_replace(str(src), str(library / "b.srt"))
    assert [p.name for p in library.iterdir()] == ["a.srt"]


# ── whose file is at the target ──────────────────────────────────────────────

_FIRST_CUE = b"1\n00:00:01,000 --> 00:00:02,000\nHello.\n\n"
_BOTH_CUES = _FIRST_CUE + b"2\n00:00:03,000 --> 00:00:04,000\nBye.\n\n"


@_SHARES
@pytest.mark.parametrize("theirs", [_FIRST_CUE, _BOTH_CUES, b""], ids=["start", "same", "empty"])
def test_a_file_another_worker_created_at_the_target_stays(library, journal, share, theirs):
    """Looking like our copy, or like the start of it, does not make a file ours."""
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    real_rename = os.rename

    def worker_is_faster(a, b):
        real_rename(a, b)
        if str(a) == str(src):
            dst.write_bytes(theirs)

    with share_of_kind(share), patch("os.rename", worker_is_faster), pytest.raises(FileExistsError):
        move_no_replace(str(src), str(dst))
    assert dst.read_bytes() == theirs
    assert src.read_bytes() == _BOTH_CUES
    assert _hidden(library) == [] and list(journal.iterdir()) == []


@_SHARES
def test_a_file_created_at_the_target_after_a_crash_stays(library, journal, share):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    _crash_while_parked(journal, src, dst, share=share)
    dst.write_bytes(_FIRST_CUE)
    recover_interrupted_moves()
    assert dst.read_bytes() == _FIRST_CUE and src.read_bytes() == _BOTH_CUES
    assert _hidden(library) == [] and list(journal.iterdir()) == []


_DIES_WHILE_COPYING = """
import os, shutil
real = shutil.copyfileobj
def half(reader, writer, *_):
    if os.path.basename(writer.name).startswith(".sublarr-") and "bare" in share:
        return real(reader, writer)
    writer.write(reader.read(20))
    writer.flush()
    os._exit(47)
shutil.copyfileobj = half
"""


def test_a_half_written_copy_is_removed_by_its_claim(library, journal):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    run_and_crash(
        _DIES_WHILE_COPYING + _SINGLE_MOVE, journal, src, dst, before_call=99, share="bare"
    )
    assert dst.read_bytes() == _BOTH_CUES[:20] and not src.exists()
    assert recover_interrupted_moves() == 1
    assert [p.name for p in library.iterdir()] == ["a.srt"]
    assert src.read_bytes() == _BOTH_CUES and list(journal.iterdir()) == []


def test_a_half_written_copy_is_never_seen_at_the_target(library, journal):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    run_and_crash(
        _DIES_WHILE_COPYING + _SINGLE_MOVE, journal, src, dst, before_call=99, share="no_links"
    )
    assert not dst.exists()
    assert recover_interrupted_moves() == 1
    assert [p.name for p in library.iterdir()] == ["a.srt"] and list(journal.iterdir()) == []


def test_a_half_written_copy_replaced_after_the_crash_is_kept_in_the_trash(
    library, journal, monkeypatch
):
    """The name was ours, the file under it may be another one: nothing is destroyed."""
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(library), raising=False)
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    run_and_crash(
        _DIES_WHILE_COPYING + _SINGLE_MOVE, journal, src, dst, before_call=99, share="bare"
    )
    incoming = library / "incoming"
    incoming.write_bytes(_FIRST_CUE)
    os.replace(incoming, dst)
    assert recover_interrupted_moves() == 1
    assert src.read_bytes() == _BOTH_CUES
    (kept,) = (library / ".sublarr_trash").rglob("b.srt")
    assert kept.read_bytes() == _FIRST_CUE


_DISK_FULL = """
import errno, shutil
def full(*_):
    raise OSError(errno.ENOSPC, "disk full")
shutil.copyfileobj = full
"""


@pytest.mark.parametrize("share", ["no_links", "bare"])
def test_a_file_put_back_on_a_full_disk_survives_a_crash_at_any_step(library, journal, share):
    """The empty file that claims the old name never ends up as the subtitle."""
    src, dst = library / "a.srt", library / "b.srt"
    program = _DISK_FULL + _SINGLE_MOVE.replace(
        "move_no_replace(sys.argv[2]",
        "import contextlib\nwith contextlib.suppress(OSError):\n    move_no_replace(sys.argv[2]",
    )
    for step in range(1, 90):
        for path in library.iterdir():
            path.unlink()
        src.write_bytes(_BOTH_CUES)
        crashed = run_and_crash(program, journal, src, dst, before_call=step, share=share)
        _recover_later(library)
        assert {n: (library / n).read_bytes() for n in _names(library)} == {"a.srt": _BOTH_CUES}, (
            step
        )
        if not crashed:
            break
    assert step > 4 and not crashed
    assert list(journal.iterdir()) == []


def test_only_one_process_settles_the_notes(library, journal):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(b"file")
    _crash_while_parked(journal, src, dst)
    with move_journal.only_recovery() as alone:
        assert alone
        assert recover_interrupted_moves() == 0 and not src.exists()
    assert recover_interrupted_moves() == 1 and src.read_bytes() == b"file"


def test_notes_of_a_recreated_container_are_settled_after_the_start(library, journal, monkeypatch):
    """A new container has a new hostname; only time tells that the old one is gone."""
    from flask import Flask

    from services import sidecar_move

    parked = library / (move_journal.PARK_PREFIX + "0" * 32)
    parked.write_bytes(b"file")
    journal.mkdir()
    note = journal / "note.json"
    entry = {"src": str(library / "a.srt"), "parked": str(parked), "identity": _digest(b"file")}
    owner = {"host": "old-container", "pid": 1, "started": "1"}
    note.write_text(json.dumps({"kind": "move", "owner": owner, "files": [entry]}))
    now, finished = [time.time()], threading.Event()

    def sleep(seconds):
        now[0] += seconds
        if now[0] - start > sidecar_move._SETTLE_ROUNDS * sidecar_move._SETTLE_EVERY_S - 1:
            finished.set()

    start = now[0]
    monkeypatch.setattr(sidecar_move, "settle_pending_moves", lambda: 0)
    monkeypatch.setattr(sidecar_move.time, "sleep", sleep)
    monkeypatch.setattr(move_journal.time, "time", lambda: now[0])
    sidecar_move.settle_leftovers_after_start(Flask(__name__))
    assert finished.wait(10)
    for thread in threading.enumerate():
        if thread.name == "settle-leftovers":
            thread.join(10)
    assert (library / "a.srt").read_bytes() == b"file" and not parked.exists()


# ── somebody writes between two steps of a rollback ──────────────────────────


def _with_quality(path, data, quality):
    path.write_bytes(data)
    Path(f"{path}.q").write_bytes(quality)
    return ((f"{path}.q", str(path.with_name("b.srt")) + ".q"),)


@_SHARES
@pytest.mark.parametrize("theirs", [_FIRST_CUE, _BOTH_CUES], ids=["other", "same"])
def test_a_rollback_keeps_a_file_saved_right_before_the_take_back(library, journal, share, theirs):
    """Our file is at the target, its metadata cannot follow, a worker replaces the file."""
    from utils import atomic_write

    src, dst = library / "a.srt", library / "b.srt"
    companions = _with_quality(src, _BOTH_CUES, b"quality")
    real_publish, real_same = atomic_write._publish, atomic_write._same_contents
    saved = []

    def metadata_place_is_taken(source, target, *args):
        if str(target) == f"{dst}.q":
            Path(target).write_bytes(b"foreign")
        return real_publish(source, target, *args)

    def then_a_worker_saves(a, b):
        answer = real_same(a, b)
        if str(a) == str(dst) and not saved:
            saved.append(True)
            incoming = library / "incoming"
            incoming.write_bytes(theirs)
            os.replace(incoming, dst)
        return answer

    with (
        share_of_kind(share),
        patch.object(atomic_write, "_publish", metadata_place_is_taken),
        patch.object(atomic_write, "_same_contents", then_a_worker_saves),
        pytest.raises(FileExistsError),
    ):
        move_no_replace(str(src), str(dst), companions=companions)
    assert saved and dst.read_bytes() == theirs
    assert src.read_bytes() == _BOTH_CUES and Path(f"{src}.q").read_bytes() == b"quality"
    assert Path(f"{dst}.q").read_bytes() == b"foreign"


@pytest.mark.parametrize("share", ["no_links", "bare"])
def test_a_file_saved_while_ours_is_put_back_on_a_full_disk_stays(library, journal, share):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    real_rename = os.rename

    def worker_saves_at_once(a, b):
        real_rename(a, b)
        if str(a) == str(src):
            src.write_bytes(_FIRST_CUE)

    full = OSError(errno.ENOSPC, "disk full")
    with (
        share_of_kind(share),
        patch("utils.atomic_write.shutil.copyfileobj", side_effect=full),
        patch("os.rename", worker_saves_at_once),
        pytest.raises(OSError),
    ):
        move_no_replace(str(src), str(dst))
    assert src.read_bytes() == _FIRST_CUE and not dst.exists()
    (parked,) = [p for p in _hidden(library) if p.name.startswith(move_journal.PARK_PREFIX)]
    assert parked.read_bytes() == _BOTH_CUES and list(journal.iterdir())


def _crash_between_the_two(journal, src, dst, share):
    """Kill a move with the subtitle at its target and the metadata still parked."""
    for step in range(1, 90):
        for path in src.parent.iterdir():
            path.unlink()
        for note in journal.iterdir() if journal.exists() else ():
            note.unlink()
        _with_quality(src, _BOTH_CUES, b"quality")
        assert run_and_crash(_MOVE, journal, src, dst, before_call=step, share=share)
        if dst.exists() and dst.read_bytes() == _BOTH_CUES and not Path(f"{dst}.q").exists():
            return
    raise AssertionError("never crashed between the two")


@_SHARES
def test_a_move_killed_between_its_files_is_completed(library, journal, share):
    """Nothing at the target is taken back, so nobody has to prove whose it is."""
    src, dst = library / "a.srt", library / "b.srt"
    _crash_between_the_two(journal, src, dst, share)
    replaced = library / "copy"  # equal contents, other inode: like after a remount
    replaced.write_bytes(_BOTH_CUES)
    os.replace(replaced, dst)
    recover_interrupted_moves()
    assert _names(library) == ["b.srt", "b.srt.q"]
    assert dst.read_bytes() == _BOTH_CUES and Path(f"{dst}.q").read_bytes() == b"quality"
    assert list(journal.iterdir()) == []


@_SHARES
def test_an_equal_file_of_somebody_else_is_not_taken_back_after_a_crash(library, journal, share):
    src, dst = library / "a.srt", library / "b.srt"
    _crash_between_the_two(journal, src, dst, share)
    replaced = library / "copy"
    replaced.write_bytes(_BOTH_CUES)
    os.replace(replaced, dst)
    Path(f"{dst}.q").write_bytes(b"foreign")  # so the move cannot be completed
    recover_interrupted_moves()
    assert dst.read_bytes() == _BOTH_CUES and Path(f"{dst}.q").read_bytes() == b"foreign"
    assert src.read_bytes() == _BOTH_CUES and Path(f"{src}.q").read_bytes() == b"quality"


@pytest.mark.parametrize("taken", [1, 2], ids=["subtitle_taken", "both_taken"])
def test_scores_go_to_the_trash_with_the_lines_they_describe(library, journal, monkeypatch, taken):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(library), raising=False)
    src, dst = library / "a.srt", library / "b.srt"
    program = _MOVE.replace(".q", ".quality.json")
    quality = Path(f"{src}.quality.json")
    for step in range(1, 20):
        src.write_bytes(_BOTH_CUES)
        quality.write_bytes(b"[0.7, 0.3]")
        assert run_and_crash(program, journal, src, dst, before_call=step)
        if not src.exists() and quality.exists() == (taken == 1):
            break
        recover_interrupted_moves()
    src.write_bytes(_FIRST_CUE)
    recover_interrupted_moves()
    assert src.read_bytes() == _FIRST_CUE and not quality.exists()
    (kept,) = (library / ".sublarr_trash").rglob("a.srt")
    assert kept.read_bytes() == _BOTH_CUES
    assert Path(f"{kept}.quality.json").read_bytes() == b"[0.7, 0.3]"
    assert _hidden(library) == [library / ".sublarr_trash"]


@_SHARES
def test_a_recovery_killed_at_any_step_loses_nothing(library, journal, share, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(library), raising=False)
    src, dst = library / "a.srt", library / "b.srt"
    recover = f"""
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from config import get_settings
get_settings().media_path = {str(library)!r}
from utils.atomic_write import recover_interrupted_moves
recover_interrupted_moves()
"""
    for step in range(1, 90):
        shutil.rmtree(library)
        library.mkdir()
        src.write_bytes(_BOTH_CUES)
        _crash_while_parked(journal, src, dst, share=share)
        src.write_bytes(_FIRST_CUE)
        crashed = run_and_crash(recover, journal, before_call=step, share=share)
        _recover_later(library)
        kept = [p for p in library.rglob("*.srt") if ".sublarr_trash" in str(p)]
        assert src.read_bytes() == _FIRST_CUE, step
        assert [p.read_bytes() for p in kept] == [_BOTH_CUES], step
        assert list(journal.iterdir()) == [], step
        if not crashed:
            break
    assert step > 3 and not crashed


@pytest.mark.parametrize(
    "beneath",
    [[], [".keep"], ["a.srt"], ["b.srt"]],
    ids=["empty", "with_a_file", "same_name_as_source", "same_name_as_target"],
)
@_SHARES
def test_a_note_waits_for_a_share_that_is_not_mounted_yet(library, journal, share, beneath):
    """Without the share only its bare mount point is there, and every file looks gone."""
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(_BOTH_CUES)
    _crash_while_parked(journal, src, dst, share=share)
    mounted = library.with_name("mounted")
    library.rename(mounted)
    library.mkdir()
    for name in beneath:
        (library / name).touch()
    before = sorted(journal.iterdir())

    assert recover_interrupted_moves() == 0
    assert sorted(journal.iterdir()) == before

    shutil.rmtree(library)
    mounted.rename(library)
    _recover_later(library)
    assert _names(library) == ["a.srt"] and src.read_bytes() == _BOTH_CUES
    assert list(journal.iterdir()) == []


@_SHARES
def test_old_scores_never_join_lines_saved_while_a_move_is_completed(library, journal, share):
    from utils import atomic_write

    src, dst = library / "a.srt", library / "b.srt"
    _crash_between_the_two(journal, src, dst, share)
    real_publish = atomic_write._publish

    def a_worker_saves_first(source, target, *args):
        if str(target) == f"{dst}.q":
            incoming = library / "incoming"
            incoming.write_bytes(b"another subtitle")
            os.replace(incoming, dst)
        return real_publish(source, target, *args)

    with share_of_kind(share), patch.object(atomic_write, "_publish", a_worker_saves_first):
        recover_interrupted_moves()
    recover_interrupted_moves()  # drops what is left of our own claim on the copy
    assert dst.read_bytes() == b"another subtitle" and not Path(f"{dst}.q").exists()
    assert src.read_bytes() == _BOTH_CUES and Path(f"{src}.q").read_bytes() == b"quality"
    assert list(journal.iterdir()) == []


@_SHARES
def test_scores_never_join_lines_written_into_the_moved_file(library, journal, share):
    """Saved in place after the crash: with a hard link the parked file changes too."""
    src, dst = library / "a.srt", library / "b.srt"
    _crash_between_the_two(journal, src, dst, share)
    dst.write_bytes(b"another subtitle")
    recover_interrupted_moves()
    recover_interrupted_moves()
    assert dst.read_bytes() == b"another subtitle" and not Path(f"{dst}.q").exists()
    if src.exists():
        assert src.read_bytes() == _BOTH_CUES and Path(f"{src}.q").read_bytes() == b"quality"
    else:  # the old lines were overwritten, their scores are of no use
        assert share == "links" and _names(library) == ["b.srt"]
    assert list(journal.iterdir()) == []


@_SHARES
def test_no_note_stays_when_the_last_files_left_their_folder(tmp_path, library, journal, share):
    source = tmp_path / "source"
    source.mkdir()
    src, dst = source / "a.srt", library / "b.srt"
    for step in range(1, 90):
        for path in (*source.iterdir(), *library.iterdir()):
            path.unlink()
        src.write_bytes(_BOTH_CUES)
        Path(f"{src}.q").write_bytes(b"quality")
        crashed = run_and_crash(_MOVE, journal, src, dst, before_call=step, share=share)
        _recover_later(library)
        recover_interrupted_moves()
        assert list(journal.iterdir()) == [], step
        if not crashed:
            break
    assert not crashed


def test_no_note_stays_for_the_last_file_of_a_folder_that_was_deleted(library, journal):
    path = library / "a.srt"
    program = """
from hashlib import sha256
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from utils.atomic_write import remove_exact
remove_exact(sys.argv[2], sha256(b"old").hexdigest())
"""
    for step in range(1, 90):
        path.write_bytes(b"old")
        crashed = run_and_crash(program, journal, path, before_call=step)
        recover_interrupted_moves()
        assert list(journal.iterdir()) == [], step
        if not crashed:
            break
    assert step > 2 and not crashed


def test_a_note_about_files_nobody_finds_is_dropped_in_the_end(library, journal):
    """A share that numbers its folders anew never proves that it is back."""
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(b"file")
    _crash_while_parked(journal, src, dst)
    shutil.rmtree(library)
    library.with_name("other").mkdir()
    library.with_name("other").rename(library)
    (note,) = journal.iterdir()
    content = json.loads(note.read_text())
    note.write_text(json.dumps({**content, "folder": -1}))
    assert recover_interrupted_moves() == 0
    long_ago = time.time() - 31 * 24 * 3600
    os.utime(note, (long_ago, long_ago))
    assert recover_interrupted_moves() == 1 and list(journal.iterdir()) == []


@_SHARES
def test_a_file_returns_when_its_empty_target_folder_is_gone(tmp_path, library, journal, share):
    """The hidden file is the only copy; it must not wait for a folder nobody recreates."""
    target = tmp_path / "target"
    target.mkdir()
    src = library / "a.srt"
    src.write_bytes(_BOTH_CUES)
    _crash_while_parked(journal, src, target / "b.srt", share=share)
    shutil.rmtree(target)
    _recover_later(library)
    assert src.read_bytes() == _BOTH_CUES and _hidden(library) == []
    recover_interrupted_moves()
    assert list(journal.iterdir()) == []


@_SHARES
def test_no_note_stays_for_a_finished_move_whose_source_folder_is_gone(
    tmp_path, library, journal, share
):
    source = tmp_path / "source"
    src, dst = source / "a.srt", library / "b.srt"
    checked = 0
    for step in range(1, 90):
        shutil.rmtree(source, ignore_errors=True)
        source.mkdir()
        for folder in (library, journal):
            for path in folder.iterdir() if folder.exists() else ():
                path.unlink()
        src.write_bytes(_BOTH_CUES)
        crashed = run_and_crash(_SINGLE_MOVE, journal, src, dst, before_call=step, share=share)
        if not crashed:
            break
        if dst.exists() and dst.read_bytes() == _BOTH_CUES and not list(source.iterdir()):
            checked += 1
            shutil.rmtree(source)
            recover_interrupted_moves()
            assert list(journal.iterdir()) == [], step
            assert dst.read_bytes() == _BOTH_CUES
    assert checked and not crashed


@pytest.mark.parametrize("new_scores", [False, True])
@_SHARES
def test_old_scores_go_when_the_moved_file_was_overwritten(library, journal, share, new_scores):
    """Killed with both files at the target and only the hidden names left to delete."""
    src, dst = library / "a.srt", library / "b.srt"
    scores = Path(f"{dst}.q")
    for step in range(1, 90):
        for folder in (library, journal):
            for path in folder.iterdir() if folder.exists() else ():
                path.unlink()
        _with_quality(src, _BOTH_CUES, b"quality")
        assert run_and_crash(_MOVE, journal, src, dst, before_call=step, share=share)
        if scores.exists() and scores.read_bytes() == b"quality" and len(_hidden(library)) == 2:
            break
    dst.write_bytes(b"another subtitle")
    if new_scores:
        scores.write_bytes(b"new quality")
    _recover_later(library)
    recover_interrupted_moves()
    assert dst.read_bytes() == b"another subtitle"
    assert scores.exists() == new_scores
    assert not new_scores or scores.read_bytes() == b"new quality"
    assert _hidden(library) == [] and list(journal.iterdir()) == []
