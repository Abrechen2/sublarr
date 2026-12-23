from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from db.models.assistant_access import Connector, Proposal
from extensions import db
from routes import assistant_access as access
from tests.ui_session_helpers import grant_ui_session

ADMIN = "/api/v1/assistant-access"
BASE = "/connector/v1/"


def grant(client, role):
    with client.session_transaction() as sess:
        grant_ui_session(sess)
    r = client.post(ADMIN, json=dict(label="Lab", role=role))
    assert r.status_code == 201
    return r.json["id"], {"Authorization": "Bearer " + r.json["credential"]}


def test_mcp_no_ambient_access(client):
    assert client.post(ADMIN, json={}).status_code == 403
    with client.session_transaction() as sess:
        grant_ui_session(sess)
        sess["ui_free"] = True
    assert client.post(ADMIN, json=dict(label="x", role="operator")).status_code == 403
    assert client.post(BASE + "overview", json={}).status_code == 401


def test_revocation_and_role(client):
    key, headers = grant(client, "reader")

    def call(tool):
        return client.post(BASE + tool, json={}, headers=headers)

    assert call("overview").status_code == 200
    assert call("request_restore").status_code == 403
    assert call("repair_preview").status_code == 403
    assert call("check_text").status_code == 403
    assert call("exec").status_code == 403
    assert (
        client.post(
            BASE + "overview", json={}, headers={**headers, "Origin": "http://example.test"}
        ).status_code
        == 403
    )
    assert "credential" not in client.get(ADMIN).json["clients"][0]
    assert client.post(ADMIN + "/" + key + "/revoke", json={}).status_code == 200
    assert call("overview").status_code == 401


@pytest.mark.parametrize("change", ["ok", "edited", "expired", "rejected", "revoked"])
def test_verify_before_local_restore(change, client, tmp_path, monkeypatch):
    key, headers = grant(client, "operator")
    monkeypatch.setattr(access, "get_settings", lambda: SimpleNamespace(media_path=str(tmp_path)))
    path = tmp_path / "Title.de.srt"
    from datetime import UTC, datetime

    path.write_text("test")
    db.session.add(
        access.SubtitleHash(
            file_path=str(path),
            language="de",
            format="srt",
            file_size=4,
            content_hash="hash",
            last_scanned=datetime.now(UTC),
        )
    )
    db.session.commit()
    candidate = access.scanner.RepairCandidate(str(path), "de", "srt", "hash", "test", "id")
    report = access.scanner.ScanReport(
        candidates=[candidate], untouched=0, missing_from_disk=0, unresolvable=0, already_repaired=0
    )

    def scan(**kw):
        assert kw["paths"] == [str(path)]
        assert not access.job._lock.locked()
        return report

    monkeypatch.setattr(access.scanner, "scan", scan)
    monkeypatch.setattr(access, "find_existing_bak", lambda file: str(path))
    monkeypatch.setattr(access.runner, "_pristine_bak", lambda c: b"original")
    repair = Mock(return_value=access.runner.RepairOutcome(str(path), "repaired"))
    monkeypatch.setattr(access.runner, "repair_one", repair)
    r = client.post(BASE + "repair_preview", headers=headers, json={})
    assert r.status_code == 200 and r.json["warning"] and not r.json["downloads"]
    ref = r.json["files"][0]["file_ref"]
    req = client.post(
        BASE + "request_restore", headers=headers, json=dict(file_ref=ref, language="de")
    ).json
    assert req["status"] == "pending" and req["warning"]
    repair.assert_not_called()
    route = ADMIN + "/" + req["request_id"] + "/decision"
    body = dict(action="approve", confirm=True)
    assert (
        client.application.test_client().post(route, json=body, headers=headers).status_code == 403
    )
    if change == "edited":
        path.write_text("do not touch")
    if change == "expired":
        with client.application.app_context():
            db.session.get(Proposal, req["request_id"]).expires = 0
            db.session.commit()
    if change == "rejected":
        body["action"] = "reject"
    if change == "revoked":
        client.post(ADMIN + "/" + key + "/revoke", json={})
    r = client.post(route, json=body)
    if change == "ok":
        assert r.json["status"] == "repaired"
        repair.assert_called_once_with(candidate, dry_run=False, local_only=True)
    else:
        repair.assert_not_called()
    assert client.post(route, json=body).status_code == 409


def test_download_has_no_credentials(client):
    from io import BytesIO
    from zipfile import ZipFile

    assert client.get(ADMIN + "/download").status_code == 403
    _, headers = grant(client, "reader")
    response = client.get(ADMIN + "/download")
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        assert set(archive.namelist()) == {"server.py", "smoke.py", "README.md"}
        for name in archive.namelist():
            assert headers["Authorization"].split()[1].encode() not in archive.read(name)


def test_downloaded_mcp_stdio(client, tmp_path):
    import os
    import subprocess
    from io import BytesIO
    from threading import Thread
    from zipfile import ZipFile

    from werkzeug.serving import make_server

    python = os.environ.get("SUBLARR_MCP_PYTHON")
    if not python:
        pytest.skip("Set SUBLARR_MCP_PYTHON to a Python with the MCP server dependencies")
    server = make_server("127.0.0.1", 0, client.application, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for role in ("reader", "reviewer", "operator"):
            _, headers = grant(client, role)
            with ZipFile(BytesIO(client.get(ADMIN + "/download").data)) as archive:
                for name in ("server.py", "smoke.py"):
                    (tmp_path / name).write_bytes(archive.read(name))
            env = dict(
                SUBLARR_MCP_TOKEN=headers["Authorization"].split()[1],
                SUBLARR_URL=f"http://127.0.0.1:{server.server_port}",
            )
            result = subprocess.run(
                [python, str(tmp_path / "smoke.py")],
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            assert result.returncode == 0, result.stderr[-1200:]
            assert ("request_restore" in result.stdout) == (role == "operator")
            assert ("repair_preview" in result.stdout) == (role != "reader")
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_sidecar_inspection_real_files(client, tmp_path, monkeypatch):
    from datetime import UTC, datetime

    _, headers = grant(client, "reviewer")
    monkeypatch.setattr(access, "get_settings", lambda: SimpleNamespace(media_path=str(tmp_path)))
    video = tmp_path / "Title.mkv"
    video.touch()
    sidecar = tmp_path / "Title.ar.srt"
    sidecar.write_text("مرحبا", encoding="utf-8")
    row = access.WantedItem(
        item_type="movie",
        file_path=str(video),
        target_language="ar",
        added_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    db.session.add(row)
    db.session.commit()
    response = client.post(BASE + "inspect_subtitles", json={"item_id": row.id}, headers=headers)
    assert response.status_code == 200
    assert response.json["items"][0]["size"] == sidecar.stat().st_size
    assert str(tmp_path) not in response.text


def test_mcp_page_and_last_use(client, tmp_path, monkeypatch):
    from datetime import UTC, datetime

    key, headers = grant(client, "reviewer")
    monkeypatch.setattr(access, "get_settings", lambda: SimpleNamespace(media_path=str(tmp_path)))
    paths = []
    for n in range(3):
        path = tmp_path / f"{n}.de.srt"
        path.write_text("test")
        paths.append(str(path))
        db.session.add(
            access.SubtitleHash(
                file_path=str(path),
                language="de",
                format="srt",
                file_size=4,
                content_hash="hash",
                last_scanned=datetime.now(UTC),
            )
        )
    db.session.commit()
    mock = Mock(return_value="hash")
    monkeypatch.setattr(access.scanner, "content_hash", mock)
    first = client.post(BASE + "repair_preview", headers=headers, json={"limit": 2}).json
    assert first["scanned"] == 2 and first["next_cursor"]
    assert [a.args[0] for a in mock.call_args_list] == paths[:2]
    second = client.post(
        BASE + "repair_preview", headers=headers, json={"limit": 2, "cursor": first["next_cursor"]}
    ).json
    assert second["scanned"] == 1 and second["next_cursor"] is None
    assert mock.call_args.args == (paths[-1],)
    assert db.session.get(Connector, key).last_used


def test_wrong_episodes_pages_each_file_once(client, tmp_path, monkeypatch):
    """#126 (2): a file with several downloads must not reappear on later pages."""
    from datetime import UTC, datetime

    from db.models.providers import SubtitleDownload

    _, headers = grant(client, "reviewer")
    monkeypatch.setattr(access, "get_settings", lambda: SimpleNamespace(media_path=str(tmp_path)))
    first, second = tmp_path / "A.mkv", tmp_path / "B.mkv"
    for path in (first, second):
        path.touch()
    for path in (first, first, second):
        db.session.add(
            SubtitleDownload(
                file_path=str(path),
                language="de",
                provider_name="source",
                subtitle_id="1",
                downloaded_at=datetime.now(UTC),
            )
        )
    db.session.commit()
    seen = []

    def scan(language, paths):
        seen.append(list(paths))
        return []

    monkeypatch.setattr("services.wrong_episode_audit.scan_wrong_episodes", scan)
    cursor, pages = "0", 0
    while cursor is not None and pages < 5:
        page = client.post(
            BASE + "wrong_episodes", headers=headers, json={"limit": 1, "cursor": cursor}
        ).json
        cursor, pages = page["next_cursor"], pages + 1
    assert seen == [[str(first)], [str(second)]]


def test_lookup_filters_unrelated_downloads(client, tmp_path):
    with client.application.app_context():
        _assert_filtered_lookup(tmp_path)


def _assert_filtered_lookup(tmp_path):
    from datetime import UTC, datetime

    from db.models.providers import SubtitleDownload

    base = tmp_path / "a_!%b"
    for path in (base, tmp_path / "axyb"):
        db.session.add(
            SubtitleDownload(
                file_path=f"{path}.mkv",
                language="de",
                provider_name="source",
                subtitle_id="123",
                downloaded_at=datetime.now(UTC),
            )
        )
    db.session.commit()
    assert list(access.scanner._download_index("de", [f"{base}.de.srt"])) == [(str(base), "de")]
