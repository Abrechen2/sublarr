"""Versioned subtitle backups: a small ring of earlier states per sidecar.

The single-slot ``.bak`` keeps the state before Sublarr first changed a file.
Every later change keeps the state right before it as a version, so undoing
an action restores the version its row recorded, not the oldest state.
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta

import pytest

_V0 = "1\n00:00:01,000 --> 00:00:02,000\n[MUSIC] Hallo\n"
_V1 = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
_V2 = "1\n00:00:01,000 --> 00:00:02,000\nHallo!\n"
_V3 = "1\n00:00:01,000 --> 00:00:02,000\nHallo!!\n"


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def sidecar(tmp_path):
    show = tmp_path / "Show" / "Season 01"
    show.mkdir(parents=True)
    (show / "Show - S01E01.mkv").write_bytes(b"video")
    path = str(show / "Show - S01E01.de.srt")
    _write(path, _V0)
    return path


# ── taking backups ───────────────────────────────────────────────────────────


def test_first_change_keeps_the_single_slot_original(sidecar):
    from services.subtitle_versions import backup_before_change, list_versions
    from subtitle_filename import bak_path_for

    ref = backup_before_change(sidecar)

    assert ref == bak_path_for(sidecar)
    assert _read(ref) == _V0
    assert list_versions(sidecar) == []


def test_later_changes_keep_the_state_right_before_them(sidecar):
    from services.subtitle_versions import backup_before_change
    from subtitle_filename import bak_path_for, is_version_backup

    backup_before_change(sidecar)
    _write(sidecar, _V1)

    ref = backup_before_change(sidecar)

    assert is_version_backup(ref)
    assert _read(ref) == _V1
    assert _read(bak_path_for(sidecar)) == _V0, "the original slot is never rewritten"


def test_an_unchanged_file_takes_no_second_version(sidecar):
    from services.subtitle_versions import backup_before_change, list_versions

    backup_before_change(sidecar)
    _write(sidecar, _V1)
    first = backup_before_change(sidecar)

    again = backup_before_change(sidecar)

    assert again == first
    assert list_versions(sidecar) == [first]


def test_the_ring_keeps_only_the_newest_versions(sidecar, monkeypatch):
    import services.subtitle_versions as sv

    monkeypatch.setattr(sv, "MAX_SUBTITLE_VERSIONS", 2)
    sv.backup_before_change(sidecar)
    refs = []
    for text in (_V1, _V2, _V3):
        _write(sidecar, text)
        refs.append(sv.backup_before_change(sidecar))

    # The oldest waits until the change is recorded: it may fail, and cost no version then.
    assert sv.list_versions(sidecar) == refs[::-1]
    sv.prune_after_change(refs[2])
    assert sv.list_versions(sidecar) == [refs[2], refs[1]]
    assert not os.path.exists(refs[0])


def test_versions_only_skips_the_single_slot(sidecar):
    from services.subtitle_versions import backup_before_change
    from subtitle_filename import find_existing_bak, is_version_backup

    ref = backup_before_change(sidecar, versions_only=True)

    assert is_version_backup(ref)
    assert _read(ref) == _V0
    assert find_existing_bak(sidecar) is None


def test_no_space_for_a_backup_raises_and_writes_nothing(sidecar, monkeypatch):
    import services.subtitle_versions as sv
    from subtitle_filename import bak_dir_for

    sv.backup_before_change(sidecar)
    _write(sidecar, _V1)
    monkeypatch.setattr(sv, "_free_bytes", lambda _path: 10)

    with pytest.raises(OSError):
        sv.backup_before_change(sidecar)

    assert _read(sidecar) == _V1
    assert sv.list_versions(sidecar) == []
    assert not [f for f in os.listdir(bak_dir_for(sidecar)) if f.startswith(".tmp")]


def test_a_version_keeps_the_mtime_of_the_state_it_holds(sidecar):
    from services.subtitle_versions import backup_before_change

    backup_before_change(sidecar)
    _write(sidecar, _V1)
    os.utime(sidecar, (1_700_000_000, 1_700_000_000))

    ref = backup_before_change(sidecar)

    assert os.stat(ref).st_mtime == 1_700_000_000


# ── restoring ────────────────────────────────────────────────────────────────


def test_restore_version_puts_it_back_and_keeps_the_current_state(sidecar):
    from services.subtitle_versions import backup_before_change, list_versions, restore_version

    backup_before_change(sidecar)
    _write(sidecar, _V1)
    ref = backup_before_change(sidecar)
    _write(sidecar, _V2)

    restore_version(sidecar, ref)

    assert _read(sidecar) == _V1
    kept = [_read(v) for v in list_versions(sidecar)]
    assert _V2 in kept, "the state the restore replaced stays as a version"
    assert os.path.exists(ref)


def test_restore_version_failure_leaves_the_file_as_it_was(sidecar, monkeypatch):
    import services.subtitle_versions as sv
    from services.subtitle_restore import RestoreError

    sv.backup_before_change(sidecar)
    _write(sidecar, _V1)
    ref = sv.backup_before_change(sidecar)
    _write(sidecar, _V2)
    monkeypatch.setattr(sv, "_free_bytes", lambda _path: 10)

    with pytest.raises(RestoreError):
        sv.restore_version(sidecar, ref)

    assert _read(sidecar) == _V2


def test_restoring_keeps_the_version_it_restores_in_a_full_ring(sidecar, monkeypatch):
    import services.subtitle_versions as sv

    monkeypatch.setattr(sv, "MAX_SUBTITLE_VERSIONS", 1)
    sv.backup_before_change(sidecar)
    _write(sidecar, _V1)
    ref = sv.backup_before_change(sidecar)
    _write(sidecar, _V2)

    sv.restore_version(sidecar, ref)

    assert _read(sidecar) == _V1


# ── retention ────────────────────────────────────────────────────────────────


def test_retention_counts_a_version_from_its_stamp_not_its_mtime(sidecar):
    from services.subtitle_backups import cleanup_subtitle_baks
    from services.subtitle_versions import backup_before_change

    backup_before_change(sidecar)
    _write(sidecar, _V1)
    os.utime(sidecar, (time.time() - 90 * 86400,) * 2)  # an old file, kept just now
    ref = backup_before_change(sidecar)
    root = os.path.dirname(os.path.dirname(os.path.dirname(sidecar)))

    result = cleanup_subtitle_baks([root], older_than_days=30)

    assert os.path.exists(ref), result
    assert ref not in result["deleted"]


def test_retention_purges_an_old_version(sidecar):
    from services.subtitle_backups import cleanup_subtitle_baks, iter_subtitle_baks
    from subtitle_filename import VERSION_STAMP_FORMAT, version_path_for

    old = (datetime.now(UTC) - timedelta(days=60)).strftime(VERSION_STAMP_FORMAT)
    ref = version_path_for(sidecar, old)
    os.makedirs(os.path.dirname(ref))
    _write(ref, _V1)
    root = os.path.dirname(os.path.dirname(os.path.dirname(sidecar)))
    assert ref in list(iter_subtitle_baks([root]))

    result = cleanup_subtitle_baks([root], older_than_days=30)

    assert ref in result["deleted"]
    assert not os.path.exists(ref)
    assert _read(sidecar) == _V0


def test_equal_stat_does_not_reuse_a_cached_comparison(sidecar):
    from services.subtitle_versions import snapshot_version

    first = snapshot_version(sidecar)
    assert snapshot_version(sidecar) == first
    st = os.stat(sidecar)
    newer = _V0.replace("Hallo", "Hello")
    _write(sidecar, newer)
    os.utime(sidecar, ns=(st.st_atime_ns, st.st_mtime_ns))

    second = snapshot_version(sidecar)
    assert _read(second) == newer
    assert _read(first) == _V0


def test_version_changing_during_copy_is_never_published(sidecar, monkeypatch):
    import shutil

    from services.subtitle_restore import RestoreError
    from services.subtitle_versions import restore_version, snapshot_version

    version = snapshot_version(sidecar)
    _write(sidecar, _V2)
    copy = shutil.copyfileobj

    def change_during_copy(reader, writer):
        copy(reader, writer)
        if reader.name == version:
            _write(version, _V3)

    monkeypatch.setattr(shutil, "copyfileobj", change_during_copy)
    with pytest.raises(RestoreError):
        restore_version(sidecar, version)
    assert _read(sidecar) == _V2


def test_version_replaced_while_preserving_active_is_not_installed(sidecar, monkeypatch):
    from services import subtitle_versions
    from services.subtitle_restore import RestoreError

    snapshot = subtitle_versions.snapshot_version
    version = snapshot(sidecar)
    _write(sidecar, _V2)

    def preserve(*args, **kwargs):
        result = snapshot(*args, **kwargs)
        _write(version, _V3)
        return result

    monkeypatch.setattr(subtitle_versions, "snapshot_version", preserve)
    with pytest.raises(RestoreError):
        subtitle_versions.restore_version(sidecar, version)
    assert _read(sidecar) == _V2 and _read(version) == _V3
