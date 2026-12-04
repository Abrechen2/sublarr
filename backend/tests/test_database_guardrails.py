"""Boot-time database guardrails: quick_check, persistent-volume detection, backup."""

import sqlite3

import pytest

import database_guardrails as g

OVERLAY_ROOT = (
    "25 1 0:50 / / rw,relatime - overlay overlay rw,lowerdir=/x,upperdir=/y,workdir=/z\n"
    "30 25 0:51 / /proc rw - proc proc rw\n"
)
WITH_CONFIG_MOUNT = OVERLAY_ROOT + "40 25 8:1 /appdata/sublarr /config rw - ext4 /dev/sda1 rw\n"


def _make_db(path, rows=50):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("CREATE INDEX ix ON t(v)")
    conn.executemany("INSERT INTO t (v) VALUES (?)", [(f"row{i}" * 20,) for i in range(rows)])
    conn.commit()
    conn.close()


class TestQuickCheck:
    def test_healthy_file_is_ok(self, tmp_path):
        db = tmp_path / "ok.db"
        _make_db(db)
        assert g.run_quick_check(str(db))["status"] == "ok"

    def test_corrupted_file_fails(self, tmp_path):
        db = tmp_path / "bad.db"
        _make_db(db, rows=500)
        raw = bytearray(db.read_bytes())
        # Trash an index/table page past the header and the schema page.
        for i in range(4096 * 2, len(raw) - 4096 * 0, 7):
            raw[i] = 0xFF
        db.write_bytes(bytes(raw))
        result = g.run_quick_check(str(db))
        assert result["status"] == "failed"
        assert result["message"]

    def test_garbage_file_fails_not_raises(self, tmp_path):
        db = tmp_path / "garbage.db"
        db.write_bytes(b"this is not a sqlite database" * 200)
        assert g.run_quick_check(str(db))["status"] == "failed"

    def test_missing_file_is_not_created(self, tmp_path):
        db = tmp_path / "missing.db"
        assert g.run_quick_check(str(db))["status"] == "error"
        assert not db.exists()


class TestPersistentVolume:
    def test_overlay_root_is_not_persistent(self, tmp_path):
        r = g.check_persistent_volume("/config", mountinfo=OVERLAY_ROOT, in_container=True)
        assert r["persistent"] is False

    def test_dedicated_mount_is_persistent(self):
        r = g.check_persistent_volume("/config", mountinfo=WITH_CONFIG_MOUNT, in_container=True)
        assert r["persistent"] is True

    def test_subdir_of_mount_is_persistent(self):
        r = g.check_persistent_volume(
            "/config/data", mountinfo=WITH_CONFIG_MOUNT, in_container=True
        )
        assert r["persistent"] is True

    def test_not_a_container_cannot_tell(self):
        r = g.check_persistent_volume("/config", mountinfo=OVERLAY_ROOT, in_container=False)
        assert r["persistent"] is None

    def test_unreadable_mountinfo_cannot_tell(self):
        r = g.check_persistent_volume("/config", mountinfo=None, in_container=True)
        assert r["persistent"] is None

    def test_non_overlay_root_cannot_tell(self):
        info = "25 1 8:1 / / rw - ext4 /dev/sda1 rw\n"
        r = g.check_persistent_volume("/config", mountinfo=info, in_container=True)
        assert r["persistent"] is None

    def test_escaped_spaces_in_mountpoint(self):
        info = OVERLAY_ROOT + "40 25 8:1 / /my\\040data rw - ext4 /dev/sda1 rw\n"
        r = g.check_persistent_volume("/my data", mountinfo=info, in_container=True)
        assert r["persistent"] is True


class TestBlock:
    def test_sqlite_block_flags_attention_on_failure(self, tmp_path):
        db = tmp_path / "garbage.db"
        db.write_bytes(b"x" * 5000)
        g.run_boot_checks(str(db), str(tmp_path), postgres=False)
        block = g.get_database_block()
        assert block["backend"] == "sqlite"
        assert block["quick_check"]["status"] == "failed"
        assert block["needs_attention"] is True

    def test_healthy_block_needs_no_attention(self, monkeypatch, tmp_path):
        db = tmp_path / "ok.db"
        _make_db(db)
        monkeypatch.setattr(g, "_in_container", lambda: False)
        g.run_boot_checks(str(db), str(tmp_path), postgres=False)
        block = g.get_database_block()
        assert block["quick_check"]["status"] == "ok"
        assert block["needs_attention"] is False

    def test_postgres_skips_quick_check(self, tmp_path):
        g.run_boot_checks("", str(tmp_path), postgres=True)
        block = g.get_database_block()
        assert block["backend"] == "postgresql"
        assert block["quick_check"]["status"] == "skipped"

    def test_unknown_volume_is_not_a_failure(self, monkeypatch, tmp_path):
        db = tmp_path / "ok.db"
        _make_db(db)
        monkeypatch.setattr(
            g, "check_persistent_volume", lambda *a, **k: {"persistent": None, "reason": "x"}
        )
        g.run_boot_checks(str(db), str(tmp_path), postgres=False)
        assert g.get_database_block()["needs_attention"] is False

    def test_non_persistent_volume_needs_attention(self, monkeypatch, tmp_path):
        db = tmp_path / "ok.db"
        _make_db(db)
        monkeypatch.setattr(
            g, "check_persistent_volume", lambda *a, **k: {"persistent": False, "reason": "x"}
        )
        g.run_boot_checks(str(db), str(tmp_path), postgres=False)
        assert g.get_database_block()["needs_attention"] is True


class TestAtomicBackup:
    def test_backup_leaves_no_partial_file_and_is_valid(self, tmp_path):
        from database_backup import DatabaseBackup

        src = tmp_path / "src.db"
        _make_db(src)
        out = tmp_path / "backups"
        out.mkdir()
        result = DatabaseBackup(str(src), str(out)).create_backup("daily")
        names = [p.name for p in out.iterdir()]
        assert names == [result["filename"]]
        assert result["verified"] is True
        conn = sqlite3.connect(result["path"])
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 50
        conn.close()

    def test_failed_backup_removes_temp_file(self, tmp_path):
        from database_backup import DatabaseBackup
        from error_handler import DatabaseBackupError

        out = tmp_path / "backups"
        out.mkdir()
        with pytest.raises(DatabaseBackupError):
            DatabaseBackup(str(tmp_path / "nope" / "x.db"), str(out)).create_backup("daily")
        assert list(out.iterdir()) == []


def test_health_endpoint_carries_database_block(client):
    resp = client.get("/api/v1/health")
    body = resp.get_json()
    assert "database" in body
    assert {"backend", "quick_check", "persistent_volume", "needs_attention"} <= set(
        body["database"]
    )


def test_two_backups_in_the_same_second_do_not_share_a_file(tmp_path):
    """Same label and timestamp used to share destination and .part (code review, finding 2)."""
    import sqlite3
    from unittest.mock import patch

    from database_backup import DatabaseBackup

    src = tmp_path / "live.db"
    sqlite3.connect(src).executescript("CREATE TABLE t (x); INSERT INTO t VALUES (1);")
    out = tmp_path / "out"
    backup = DatabaseBackup(str(src), str(out))
    frozen = __import__("datetime").datetime(
        2026, 12, 5, 10, 0, 0, tzinfo=__import__("datetime").UTC
    )
    with patch("database_backup.datetime") as clock:
        clock.now.return_value = frozen
        first = backup.create_backup("daily")
        second = backup.create_backup("daily")
    assert first["path"] != second["path"]
    assert sorted(p.suffix for p in out.iterdir()) == [".db", ".db"]


def test_a_failing_backup_never_removes_another_ones_file(tmp_path):
    import sqlite3
    from unittest.mock import patch

    from database_backup import DatabaseBackup, DatabaseBackupError

    src = tmp_path / "live.db"
    sqlite3.connect(src).executescript("CREATE TABLE t (x);")
    out = tmp_path / "out"
    backup = DatabaseBackup(str(src), str(out))
    good = backup.create_backup("daily")["path"]
    with (
        patch("database_backup.os.replace", side_effect=OSError("disk full")),
        pytest.raises(DatabaseBackupError),
    ):
        backup.create_backup("daily")
    assert __import__("os").path.exists(good)
    assert not list(out.glob("*.part"))


def test_the_suffixed_backup_is_listed_for_rotation(tmp_path):
    import sqlite3
    from unittest.mock import patch

    from database_backup import DatabaseBackup

    src = tmp_path / "live.db"
    sqlite3.connect(src).executescript("CREATE TABLE t (x);")
    backup = DatabaseBackup(str(src), str(tmp_path / "out"))
    frozen = __import__("datetime").datetime(
        2026, 12, 5, 10, 0, 0, tzinfo=__import__("datetime").UTC
    )
    with patch("database_backup.datetime") as clock:
        clock.now.return_value = frozen
        backup.create_backup("daily")
        backup.create_backup("daily")
    names = sorted(b["filename"] for b in backup.list_backups())
    assert names == ["sublarr_daily_20261205_100000.db", "sublarr_daily_20261205_100000_1.db"]


def test_a_database_locked_beyond_the_timeout_is_not_called_corrupt(tmp_path):
    """sqlite3.OperationalError is a DatabaseError; a busy file is not a damaged one."""
    src = tmp_path / "busy.db"
    sqlite3.connect(src).executescript("CREATE TABLE t (x);")
    locker = sqlite3.connect(src, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        result = g.run_quick_check(str(src), timeout=0.1)
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    assert result["status"] == "error"
    assert "locked" in result["message"].lower()


def test_a_file_that_is_no_database_still_counts_as_failed(tmp_path):
    bad = tmp_path / "x.db"
    bad.write_bytes(b"not a database at all" * 50)
    assert g.run_quick_check(str(bad))["status"] == "failed"


def test_an_error_does_not_raise_the_alarm():
    g._state.clear()
    g._state.update(
        backend="sqlite",
        quick_check={"status": "error", "message": "locked", "checked_at": None},
        persistent_volume={"persistent": True, "reason": "dedicated_mount"},
    )
    assert g.get_database_block()["needs_attention"] is False


def test_postgres_has_no_local_volume_to_judge(tmp_path):
    block = g.run_boot_checks(str(tmp_path / "unused.db"), "/config", postgres=True)
    assert block["persistent_volume"]["persistent"] is None
    assert block["persistent_volume"]["reason"] == "postgresql"
    assert block["needs_attention"] is False


_TMPFS_MOUNTS = (
    "1 0 0:1 / / rw - overlay overlay rw\n2 1 0:2 / /config rw - tmpfs tmpfs rw,size=65536k\n"
)


def test_a_tmpfs_mount_is_not_persistent():
    result = g.check_persistent_volume("/config", mountinfo=_TMPFS_MOUNTS, in_container=True)
    assert result["persistent"] is False
    assert result["reason"] == "volatile_mount"


def test_a_bind_mount_of_a_disk_is_persistent():
    mounts = (
        "1 0 0:1 / / rw - overlay overlay rw\n2 1 8:1 /appdata /config rw - ext4 /dev/sda1 rw\n"
    )
    assert (
        g.check_persistent_volume("/config", mountinfo=mounts, in_container=True)["persistent"]
        is True
    )


def test_the_active_sqlite_file_comes_from_the_engine_url():
    from sqlalchemy.engine import make_url

    assert (
        g.active_sqlite_path(make_url("sqlite:////data/live.db"), "/config/sublarr.db")
        == "/data/live.db"
    )
    assert g.active_sqlite_path(make_url("sqlite://"), "/config/sublarr.db") == "/config/sublarr.db"
    assert g.active_sqlite_path(None, "/config/sublarr.db") == "/config/sublarr.db"
