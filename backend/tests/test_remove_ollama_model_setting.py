"""The old ``ollama_model`` setting is gone (#92 item 3).

The translation backend reads ``backend.ollama.model``; writing ``ollama_model``
changed nothing. A stored value moves to the backend when that has none.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

_DDL = (
    "CREATE TABLE config_entries "
    "(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMP NOT NULL)"
)


def _migrate(tmp_path, rows: dict[str, str]) -> dict[str, str]:
    from db.migrations.versions.om1_remove_ollama_model import move_ollama_model

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'om.db'}")
    with engine.begin() as conn:
        conn.execute(sa.text(_DDL))
        for key, value in rows.items():
            conn.execute(
                sa.text("INSERT INTO config_entries VALUES (:k, :v, '2026-01-01')"),
                {"k": key, "v": value},
            )
        move_ollama_model(conn)
        return dict(conn.execute(sa.text("SELECT key, value FROM config_entries")).fetchall())


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"ollama_model": "mine:7b"}, {"backend.ollama.model": "mine:7b"}),
        (
            {"ollama_model": "mine:7b", "backend.ollama.model": ""},
            {"backend.ollama.model": "mine:7b"},
        ),
        (
            {"ollama_model": "old:7b", "backend.ollama.model": "new:12b"},
            {"backend.ollama.model": "new:12b"},
        ),
        ({"ollama_model": "  "}, {}),
        ({"target_language": "de"}, {"target_language": "de"}),
    ],
)
def test_migration_keeps_a_stored_value(tmp_path, before, after):
    assert _migrate(tmp_path, before) == after


def test_migration_without_config_table_is_a_no_op(tmp_path):
    from db.migrations.versions.om1_remove_ollama_model import move_ollama_model

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    with engine.begin() as conn:
        assert move_ollama_model(conn) == 0


def test_untracked_database_gets_the_move_at_startup(temp_db):
    from app import create_app
    from db.config import get_config_entry, save_config_entry
    from extensions import db

    app = create_app(testing=True)
    with app.app_context():
        db.session.execute(sa.text("DROP TABLE IF EXISTS untracked_data_repairs"))
        db.session.commit()
        save_config_entry("ollama_model", "mine:7b")

    app = create_app(testing=True)
    with app.app_context():
        assert get_config_entry("backend.ollama.model") == "mine:7b"
        assert get_config_entry("ollama_model") is None


def test_setting_is_gone(client):
    from config import get_settings

    assert not hasattr(get_settings(), "ollama_model")
    assert "ollama_model" not in client.get("/api/v1/config").get_json()
    response = client.put("/api/v1/config", json={"ollama_model": "mine:7b"})
    assert response.status_code == 400


def test_backend_model_drives_hash_and_status(client):
    from config import get_settings

    with client.application.app_context():
        before = get_settings().get_translation_config_hash()
    response = client.put("/api/v1/backends/ollama/config", json={"model": "mine:7b"})
    assert response.status_code == 200
    with client.application.app_context():
        assert get_settings().get_translation_config_hash() != before
    assert client.get("/api/v1/retranslate/status").get_json()["ollama_model"] == "mine:7b"


def test_export_carries_the_model_and_import_restores_it(client):
    from db.config import get_config_entry

    client.put("/api/v1/backends/ollama/config", json={"model": "mine:7b"})
    exported = client.get("/api/v1/config/export").get_json()
    assert exported["backend.ollama.model"] == "mine:7b"

    client.put("/api/v1/backends/ollama/config", json={"model": ""})
    response = client.post("/api/v1/config/import", json={"backend.ollama.model": "mine:7b"})
    assert response.status_code == 200
    with client.application.app_context():
        assert get_config_entry("backend.ollama.model") == "mine:7b"


@pytest.mark.parametrize(("stored", "expected"), [(None, "legacy:7b"), ("kept:12b", "kept:12b")])
def test_import_of_an_old_backup(client, stored, expected):
    from db.config import get_config_entry

    if stored:
        client.put("/api/v1/backends/ollama/config", json={"model": stored})
    response = client.post("/api/v1/config/import", json={"ollama_model": "legacy:7b"})
    assert response.status_code == 200
    assert response.get_json()["skipped_invalid"] == []
    with client.application.app_context():
        assert get_config_entry("backend.ollama.model") == expected
        assert get_config_entry("ollama_model") is None


def test_zip_import_of_an_old_export(client):
    import io
    import json
    import zipfile

    from db.config import get_config_entry

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("config.json", json.dumps({"ollama_model": "legacy:7b"}))
    buffer.seek(0)
    response = client.post(
        "/api/v1/api-keys/import",
        data={"file": (buffer, "export.zip")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    with client.application.app_context():
        assert get_config_entry("backend.ollama.model") == "legacy:7b"
        assert get_config_entry("ollama_model") is None
