"""/health checks the model the user saved, although it probes in a worker thread.

Without the app context the saved model cannot be read, and the probe reported
the default model as missing.
"""

from unittest.mock import MagicMock


def test_health_looks_for_the_saved_ollama_model(client, monkeypatch):
    from db.config import save_config_entry

    with client.application.app_context():
        save_config_entry("backend.ollama.model", "gemma3:12b")
    tags = MagicMock(status_code=200)
    tags.json.return_value = {"models": [{"name": "gemma3:12b"}]}
    monkeypatch.setattr("ollama_client.get_with_checked_redirects", lambda *a, **k: tags)

    response = client.get("/api/v1/health")

    assert response.get_json()["services"]["ollama"] == "OK"
