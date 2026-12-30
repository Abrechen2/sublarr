"""Admission around a restore: pages stay up, short requests are waited for (#153)."""

import threading
import time

import pytest

import services.restore_pause as restore_pause


@pytest.fixture
def gate(client):
    return client.application.extensions["restore_pause"]


def test_pages_are_served_while_a_restore_holds_the_database(client, gate):
    with gate.hold(exclusive=True):
        assert client.get("/api/v1/config").status_code == 503
        page = client.get("/wanted")
    assert page.status_code != 503
    assert (page.get_json(silent=True) or {}).get("code") != "restore_paused"


def _running_request(app, gate, seconds):
    """Hold admission like a request that is still being served."""
    entered = threading.Event()

    def work():
        with gate.hold():
            entered.set()
            time.sleep(seconds)

    thread = threading.Thread(target=work)
    thread.start()
    assert entered.wait(5)
    return thread


def test_restore_waits_for_a_short_running_request(client, gate):
    app = client.application
    thread = _running_request(app, gate, 0.5)
    with app.app_context(), restore_pause.exclusive_pause():
        assert not thread.is_alive()
    thread.join()


def test_new_work_is_refused_while_the_restore_waits(client, gate, monkeypatch):
    app = client.application
    thread = _running_request(app, gate, 1.0)
    seen = []

    def late_request():
        time.sleep(0.3)
        # its own client: the fixture one keeps contexts across threads
        seen.append(app.test_client().get("/api/v1/config").status_code)

    late = threading.Thread(target=late_request)
    late.start()
    with app.app_context(), restore_pause.exclusive_pause():
        pass
    late.join()
    thread.join()
    assert seen == [503]


def test_running_work_may_open_another_context_while_the_restore_waits(client, gate):
    """Parallel search threads push their own app context mid-request."""
    app = client.application
    errors, entered = [], threading.Event()

    def work():
        with app.app_context():
            restore_pause.admit_work()
            entered.set()
            time.sleep(0.4)

            def child():
                with app.app_context():
                    try:
                        restore_pause.admit_work()
                    except restore_pause.PauseError as exc:
                        errors.append(exc)

            inner = threading.Thread(target=child)
            inner.start()
            inner.join()

    thread = threading.Thread(target=work)
    thread.start()
    assert entered.wait(5)
    with app.app_context(), restore_pause.exclusive_pause():
        pass
    thread.join()
    assert errors == []


def test_restore_gives_up_on_work_that_does_not_finish(client, gate, monkeypatch):
    monkeypatch.setattr(restore_pause, "DRAIN_TIMEOUT_S", 0.2, raising=False)
    app = client.application
    thread = _running_request(app, gate, 1.0)
    with (
        app.app_context(),
        pytest.raises(restore_pause.PauseError),
        restore_pause.exclusive_pause(),
    ):
        pass
    # Giving up must reopen the door.
    with gate.hold():
        pass
    thread.join()


def test_live_connection_during_a_restore_is_refused_so_the_client_retries(client, monkeypatch):
    """An exception in the handshake sent no answer at all: live updates stayed dead."""
    from extensions import socketio

    def paused(_key):
        raise restore_pause.PauseError("Restore lock busy")

    monkeypatch.setattr("ui_auth.socket_connect_allowed", paused)

    assert not socketio.test_client(client.application).is_connected()
