"""What a full restore writes into the settings table (#154)."""

import io
import json
import zipfile

import pytest

from config import get_settings
from db.config import get_all_config_entries


@pytest.fixture(autouse=True)
def _writable_dirs(client, tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_CONFIG_DIR", str(tmp_path))
    with client.application.app_context():
        monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "backups"))


def _restore(client, config, db_name=None):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"schema_version": 1, "db_backend": "sqlite"}))
        zf.writestr("config.json", json.dumps(config))
        if db_name:
            zf.writestr(db_name, b"fixture")
    archive.seek(0)
    return client.post("/api/v1/backup/full/restore", data={"file": (archive, "b.zip")})


def _entries(client):
    with client.application.app_context():
        return dict(get_all_config_entries())


def _current(client):
    with client.application.app_context():
        return get_settings().get_safe_config()


def test_a_restored_database_is_not_overwritten_by_config_json(client, monkeypatch):
    monkeypatch.setattr(
        "database_backup.DatabaseBackup.restore_backup", lambda self, path: {"restored_from": path}
    )
    before = _entries(client)

    response = _restore(client, {**_current(client), "items_per_page": 73}, "sublarr.db")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["config_imported"] == []
    after = _entries(client)
    after.pop("usage_stats_install_id", None)  # minted after every restore
    before.pop("usage_stats_install_id", None)
    assert after == before


def test_without_a_database_only_differing_settings_are_imported(client):
    config = {
        **_current(client),
        "items_per_page": 73,
        "wanted_auto_extract": True,
        "cleanup_foreign_tracks_keep_languages": ["de", "ja"],
    }
    before = _entries(client)

    response = _restore(client, config)

    assert response.status_code == 200, response.get_json()
    written = {k: v for k, v in _entries(client).items() if before.get(k) != v}
    written.pop("usage_stats_install_id", None)  # minted after every restore
    assert "port" not in written and "db_path" not in written
    assert written["items_per_page"] == "73"
    assert json.loads(written["cleanup_foreign_tracks_keep_languages"]) == ["de", "ja"]
    assert set(written) <= {
        "items_per_page",
        "wanted_auto_extract",
        "cleanup_foreign_tracks_keep_languages",
    }


def test_restoring_an_unknown_database_backup_is_404(client):
    response = client.post(
        "/api/v1/database/restore", json={"filename": "nope.db", "confirm": True}
    )
    assert response.status_code == 404


def test_an_uploaded_config_cannot_switch_on_destructive_automations(client):
    """The risk acknowledgement of PUT /config applies to a config-only restore too."""
    config = {**_current(client), "items_per_page": 73, "wanted_auto_extract": True}
    with client.application.app_context():
        get_settings().wanted_auto_extract = False

    response = _restore(client, config)

    assert response.status_code == 200, response.get_json()
    assert "wanted_auto_extract" not in response.get_json()["config_imported"]
    assert "wanted_auto_extract" not in _entries(client)
    assert _entries(client)["items_per_page"] == "73"
