"""Integration tests. Point SUBLARR_TEST_PG_SOCKET at a disposable PostgreSQL
Unix socket with a fresh sublarr_test database. Never use the configured DB.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import text

from extensions import db


@pytest.fixture
def pg_app(tmp_path, monkeypatch):
    from app import create_app
    from app_shutdown import shutdown_event_dispatchers
    from config import get_settings, reload_settings

    socket = os.environ.get("SUBLARR_TEST_PG_SOCKET")
    if not socket:
        pytest.skip("requires a disposable PostgreSQL")
    assert (Path(socket) / ".s.PGSQL.5432").is_socket()
    monkeypatch.setenv("SUBLARR_DATABASE_URL", f"postgresql://postgres@/sublarr_test?host={socket}")
    monkeypatch.setenv("SUBLARR_API_KEY", "")
    monkeypatch.setenv("SUBLARR_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("SUBLARR_PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setenv("SUBLARR_LOG_LEVEL", "ERROR")
    monkeypatch.setattr("ui_auth.setup_token", lambda: "fixture")
    reload_settings()
    app = create_app(testing=True)
    app.testing = True
    # The refusal tests keep work running on purpose.
    monkeypatch.setattr("services.restore_pause.DRAIN_TIMEOUT_S", 0.2)

    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "backups"))

    @app.get("/probe")
    def read():
        return "", 204

    @app.post("/probe")
    def write():
        db.session.execute(text("INSERT INTO pause_probe VALUES ('request')"))
        db.session.commit()
        return "", 204

    with app.app_context():
        assert db.engine.dialect.name == "postgresql"
        db.session.execute(text("CREATE TABLE IF NOT EXISTS pause_probe (writer text)"))
        db.session.execute(text("DELETE FROM pause_probe"))
        db.session.commit()
    try:
        yield app
    finally:
        shutdown_event_dispatchers(app)
        with app.app_context():
            db.engine.dispose()
            app.extensions["restore_pause"].locks.dispose()


def _restore(app):
    return app.test_client().post(
        "/api/v1/database/restore", json={"filename": "test.pgdump", "confirm": True}
    )


def test_parallel_request_during_restore(pg_app, monkeypatch):
    from services.database_restore import release_db_connections

    entered, finish = threading.Event(), threading.Event()

    def restore(*args):
        release_db_connections()
        entered.set()
        assert finish.wait(10)
        return {"restored_from": "test.pgdump"}

    monkeypatch.setattr("database_backup.DatabaseBackup.restore_backup", restore)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(_restore, pg_app)
        try:
            assert entered.wait(5)
            response = pg_app.test_client().post("/probe")
            assert response.status_code == 503
            assert response.headers["Retry-After"]
            assert response.json["code"] == "restore_paused"
            assert pg_app.test_client().get("/api/v1/health").json["status"] == "maintenance"
            assert _full_restore(pg_app).status_code == 409
        finally:
            finish.set()
        assert future.result().status_code == 200
    with pg_app.app_context():
        assert db.session.scalar(text("SELECT count(*) FROM pause_probe")) == 0
    assert pg_app.test_client().post("/probe").status_code == 204


def _full_restore(app):
    import io
    import zipfile

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("manifest.json", '{"schema_version": 1, "db_backend": "postgresql"}')
        zf.writestr("config.json", '{"items_per_page": 51}')
        zf.writestr(".encryption_key", b"fixture")
        zf.writestr("sublarr.pgdump", b"fixture")
    archive.seek(0)
    return app.test_client().post(
        "/api/v1/backup/full/restore", data={"file": (archive, "test.zip")}
    )


def _assert_refused(app, monkeypatch):
    from unittest.mock import Mock

    key = Path(os.environ["SUBLARR_CONFIG_DIR"]) / ".encryption_key"
    original = key.read_bytes() if key.exists() else None
    replace = Mock()
    monkeypatch.setattr("database_backup.DatabaseBackup.restore_backup", replace)
    save = Mock()
    monkeypatch.setattr("db.config.save_config_entry", save)
    for attempt in (_restore, _full_restore):
        response = attempt(app)
        assert response.status_code == 409
        assert response.json["code"] == "restore_busy"
    replace.assert_not_called()
    save.assert_not_called()
    assert (key.read_bytes() if key.exists() else None) == original


def test_inflight_request_between_commits_blocks_both_restores(pg_app, monkeypatch):
    entered, finish = threading.Event(), threading.Event()

    @pg_app.post("/long")
    def long_write():
        db.session.execute(text("INSERT INTO pause_probe VALUES ('old')"))
        db.session.commit()
        entered.set()
        assert finish.wait(10)
        return "", 204

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(pg_app.test_client().post, "/long")
        try:
            assert entered.wait(5)
            _assert_refused(pg_app, monkeypatch)
            with pg_app.app_context():
                assert db.session.scalar(text("SELECT writer FROM pause_probe")) == "old"
        finally:
            finish.set()
        assert future.result().status_code == 204


def _worker(url, ready, start, entered, finish):
    from flask import Flask

    from services.restore_pause import install_restore_pause
    from worker import _AppContextWorker

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = url
    db.init_app(app)
    with app.app_context():
        install_restore_pause(app, db.engine)

    from fakeredis import FakeRedis
    from rq import Queue, SimpleWorker

    class Worker(_AppContextWorker, SimpleWorker):
        pass

    app.config.update(ENTERED=entered, FINISH=finish)
    Worker.set_app(app)
    redis = FakeRedis()
    queue = Queue(connection=redis)
    queue.enqueue(_record_worker)
    worker = Worker([queue], connection=redis)
    ready.set()
    assert start.wait(20)
    worker.work(burst=True, logging_level="ERROR")


def _record_worker():
    from flask import current_app

    current_app.config["ENTERED"].set()
    assert current_app.config["FINISH"].wait(20)
    db.session.execute(text("INSERT INTO pause_probe VALUES ('worker')"))
    db.session.commit()


def test_separate_rq_worker_waits_and_then_blocks_restore(pg_app, monkeypatch):
    import multiprocessing

    from services.database_restore import restore_guard

    ctx = multiprocessing.get_context("spawn")
    ready, start, entered, finish = (ctx.Event() for _ in range(4))
    worker = ctx.Process(
        target=_worker,
        args=(pg_app.config["SQLALCHEMY_DATABASE_URI"], ready, start, entered, finish),
    )
    worker.start()
    try:
        assert ready.wait(10)
        with pg_app.app_context(), restore_guard():
            start.set()
            assert not entered.wait(0.6)
            assert db.session.scalar(text("SELECT count(*) FROM pause_probe")) == 0
        assert entered.wait(5)
        _assert_refused(pg_app, monkeypatch)
    finally:
        start.set()
        finish.set()
        worker.join(10)
    assert worker.exitcode == 0
    with pg_app.app_context():
        assert db.session.scalar(text("SELECT writer FROM pause_probe")) == "worker"


def test_scheduler_holds_pause_until_task_finishes(pg_app, monkeypatch):
    from apscheduler.triggers.interval import IntervalTrigger

    from services.database_restore import restore_guard
    from services.scheduler import JobSpec, SublarrScheduler, _tick_wrapper

    entered, finish = threading.Event(), threading.Event()

    def tick():
        entered.set()
        assert finish.wait(10)

    spec = JobSpec("restore_test", tick, IntervalTrigger(seconds=60))
    run = _tick_wrapper(pg_app, spec)
    scheduler = SublarrScheduler(pg_app.config["SQLALCHEMY_DATABASE_URI"], autostart=False)
    scheduler.attach_app(pg_app)
    from datetime import UTC, datetime

    scheduler.register_job(spec)
    scheduler.start_registered_jobs()
    dispatcher = scheduler._ensure_scheduler()
    due = datetime.now(UTC)
    dispatcher.modify_job(spec.id, next_run_time=due)
    try:
        with pg_app.app_context(), restore_guard(), ThreadPoolExecutor(1) as pool:
            scheduler.start()
            assert pool.submit(dispatcher._process_jobs).result() == 1.0
            pool.submit(run).result()
            assert not entered.wait(0.25)
            # A paused tick must not advance or remove the persisted job.
            assert dispatcher.get_job(spec.id).next_run_time == due
        assert entered.wait(5)
        _assert_refused(pg_app, monkeypatch)
    finally:
        finish.set()
        dispatcher.shutdown()


def _crash(url, entered, finish, restore_child):
    from multiprocessing.reduction import send_handle

    from flask import Flask

    from services.database_restore import restore_guard
    from services.restore_pause import install_restore_pause, restore_fds

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = url
    db.init_app(app)
    with app.app_context():
        install_restore_pause(app, db.engine)
        with restore_guard():
            if restore_child:
                # Model the still-running pg_restore child holding the socket
                # descriptor after a web process crash, without an orphan process.
                send_handle(restore_child, restore_fds()[0], os.getppid())
            entered.set()
            finish.wait(15)
            os._exit(17)  # Skip all Python cleanup as in a hard crash.


@pytest.mark.parametrize("child_alive", [False, True])
def test_crash_and_restart(pg_app, child_alive):
    import multiprocessing
    import time
    from multiprocessing.reduction import recv_handle

    from services.database_restore import restore_guard
    from services.restore_pause import PauseError

    ctx = multiprocessing.get_context("spawn")
    entered, finish = ctx.Event(), ctx.Event()
    receiver, sender = ctx.Pipe()
    owner = ctx.Process(
        target=_crash,
        args=(
            pg_app.config["SQLALCHEMY_DATABASE_URI"],
            entered,
            finish,
            sender if child_alive else None,
        ),
    )
    owner.start()
    try:
        assert entered.wait(10)
        assert pg_app.test_client().post("/probe").status_code == 503
        assert _restore(pg_app).status_code == 409
        with pg_app.app_context(), pytest.raises(PauseError):
            db.session.execute(text("INSERT INTO pause_probe VALUES ('background')"))
    finally:
        finish.set()
        owner.join(10)
    assert owner.exitcode == 17
    if child_alive:
        fd = recv_handle(receiver)
        try:
            assert pg_app.test_client().post("/probe").status_code == 503
        finally:
            os.close(fd)
    receiver.close()
    sender.close()
    deadline = time.monotonic() + 5
    while pg_app.test_client().get("/probe").status_code == 503:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    with pg_app.app_context(), restore_guard():
        assert db.session.scalar(text("SELECT count(*) FROM pause_probe")) == 0
    assert pg_app.test_client().post("/probe").status_code == 204


def test_abort_allows_immediate_retry(pg_app, monkeypatch):
    from unittest.mock import Mock

    from error_handler import DatabaseRestoreError

    restore = Mock(side_effect=[DatabaseRestoreError("aborted"), {"restored_from": "test.pgdump"}])
    monkeypatch.setattr("database_backup.DatabaseBackup.restore_backup", restore)
    assert _restore(pg_app).status_code >= 400
    assert _restore(pg_app).status_code == 200


def test_real_dump_roundtrip(pg_app, monkeypatch):
    import shutil

    from config import get_settings
    from database_backup import DatabaseBackup

    if not all(shutil.which(tool) for tool in ("pg_dump", "pg_restore")):
        pytest.skip("requires matching PostgreSQL client tools")
    # The production URL parser defaults a missing host to localhost. Pin both
    # tools to the same disposable socket as SQLAlchemy.
    monkeypatch.setattr(
        "database_backup_postgres._parse_pg_url",
        lambda url: {
            "host": os.environ["SUBLARR_TEST_PG_SOCKET"],
            "port": "5432",
            "user": "postgres",
            "password": "",
            "dbname": "sublarr_test",
        },
    )
    settings = get_settings()
    with pg_app.app_context():
        backup = DatabaseBackup(db_path=settings.db_path, backup_dir=settings.backup_dir)
        result = backup.create_backup()
        assert result["backend"] == "postgresql"
        Path(result["path"]).rename(Path(settings.backup_dir) / "test.pgdump")
    assert pg_app.test_client().post("/probe").status_code == 204
    assert _restore(pg_app).status_code == 200
    with pg_app.app_context():
        assert db.session.scalar(text("SELECT count(*) FROM pause_probe")) == 0
    assert pg_app.test_client().post("/probe").status_code == 204


def test_unconfirmed_lock_fails_closed_and_can_retry(pg_app, monkeypatch):
    from contextlib import contextmanager

    from sqlalchemy.exc import OperationalError

    from services.database_restore import restore_guard

    gate = pg_app.extensions["restore_pause"]
    real_lock = gate._lock

    @contextmanager
    def unavailable(exclusive):
        if exclusive:
            raise OperationalError("lock", {}, OSError("disconnected"))
        with real_lock(exclusive) as conn:
            yield conn

    with monkeypatch.context() as patch:
        patch.setattr(gate, "_lock", unavailable)
        _assert_refused(pg_app, patch)
    with pg_app.app_context(), restore_guard():
        assert db.session.scalar(text("SELECT count(*) FROM pause_probe")) == 0


def test_direct_transaction_must_also_finish(pg_app, monkeypatch):
    from services.database_restore import restore_guard
    from services.restore_pause import PauseError

    with pg_app.app_context():
        engine = db.engine
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pause_probe VALUES ('direct')"))
        _assert_refused(pg_app, monkeypatch)

    def write():
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO pause_probe VALUES ('late')"))

    with pg_app.app_context(), restore_guard(), ThreadPoolExecutor(1) as pool:
        with pytest.raises(PauseError):
            pool.submit(write).result()
        assert db.session.scalars(text("SELECT writer FROM pause_probe")).all() == ["direct"]


def test_lost_confirmation_during_validation_stops_before_pg_restore(pg_app):
    from flask import g

    from services.database_restore import restore_guard
    from services.restore_pause import PauseError, restore_fds

    with pg_app.app_context(), restore_guard():
        g._restore_connection.execute(text("SELECT pg_advisory_unlock_all()"))
        with pytest.raises(PauseError):
            restore_fds()
