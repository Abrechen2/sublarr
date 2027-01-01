"""A move acts on the checked bytes only, and a crash never hides a file."""

import contextlib
import json
import os
import threading
import time
from hashlib import sha256
from pathlib import Path

import pytest

from tests.file_faults import (
    run_and_crash,
    saved_just_before_it_is_taken,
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

_LINKS = pytest.mark.parametrize("links", [True, False], ids=["links", "no_links"])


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


def _hidden(folder):
    return [p for p in folder.iterdir() if p.name.startswith(".")]


@_LINKS
def test_a_file_saved_at_the_source_during_the_move_stays(library, journal, links):
    src, dst = library / "a.srt", library / "b.srt"
    src.write_bytes(b"checked")
    share = contextlib.nullcontext() if links else share_without_links()
    with share, saved_just_before_it_is_taken(src, b"download"), pytest.raises(OSError):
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


_MOVE = """
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from utils.atomic_write import move_no_replace
move_no_replace(sys.argv[2], sys.argv[3], companions=((sys.argv[2] + ".q", sys.argv[3] + ".q"),))
"""
_REPLACE = """
from hashlib import sha256
from utils import move_journal
move_journal._journal_dir = lambda: sys.argv[1]
from utils.atomic_write import atomic_write_bytes
atomic_write_bytes(sys.argv[2], b"new", expected_sha256=sha256(b"old").hexdigest())
"""


@_LINKS
def test_a_move_killed_at_any_step_is_finished_or_taken_back(library, journal, links):
    src, dst = library / "a.srt", library / "b.srt"
    for step in range(1, 40):
        for path in library.iterdir():
            path.unlink()
        src.write_bytes(b"file")
        Path(f"{src}.q").write_bytes(b"quality")
        crashed = run_and_crash(_MOVE, journal, src, dst, before_call=step, links=links)
        recover_interrupted_moves()

        names = sorted(p.name for p in library.iterdir())
        assert names in (["a.srt", "a.srt.q"], ["b.srt", "b.srt.q"]), step
        assert {p.read_bytes() for p in library.iterdir()} == {b"file", b"quality"}, step
        if not crashed:
            break
    assert step > 4 and not crashed


@_LINKS
def test_a_replacement_killed_at_any_step_leaves_one_whole_file(library, journal, links):
    path = library / "a.srt"
    for step in range(1, 40):
        path.write_bytes(b"old")
        crashed = run_and_crash(_REPLACE, journal, path, before_call=step, links=links)
        recover_interrupted_moves()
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
    assert run_and_crash(
        _MOVE.replace(', companions=((sys.argv[2] + ".q", sys.argv[3] + ".q"),)', ""),
        journal,
        src,
        dst,
        before_call=2,
    )
    src.write_bytes(b"new download")

    # Only a crash before the new name existed leaves the file without a place.
    dst.unlink(missing_ok=True)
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
