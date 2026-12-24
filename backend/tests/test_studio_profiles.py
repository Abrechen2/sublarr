from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import studio_models as models
from services import studio_profiles as profiles
from services.studio_review import review
from translation import TranslationManager

P = {"provider": "ollama", "label": "Test", "model": "gemma3:12b"}
D = {"profiles": [P, dict(P, label="B", model="test:4b")], "mode": "eco"}


@pytest.fixture
def studio(client, monkeypatch):
    from routes import video

    monkeypatch.setattr(video, "get_settings", lambda: SimpleNamespace(studio_enabled=True))
    return client


def test_save_and_isolate(studio):
    url = "/api/v1/studio/profiles"
    assert studio.put(url, json=D).status_code == 200
    assert studio.get(url).json["profiles"] == D["profiles"]
    for row in [
        dict(P, url="https://elsewhere"),
        dict(P, model="../notvalid"),
        dict(P, provider="unknown"),
        dict(P, label=""),
    ]:
        assert studio.put(url, json=dict(D, profiles=[row])).status_code == 400
    assert studio.put(url, json=dict(D, profiles=[P, P])).status_code == 400
    with patch.object(models, "get_translation_manager") as manager:
        models.translator(profiles.identifier(P))
        manager.return_value.for_model.assert_called_once_with("ollama", P["model"])
    assert profiles.limits() == (1, 4, 1)
    assert models.translation_slot.acquire()
    try:
        assert not models.translation_slot.acquire()
    finally:
        models.translation_slot.release()
    studio.put(url, json=dict(D, profiles=[]))
    with pytest.raises(ValueError):
        models.translator(profiles.identifier(P))


def test_profiles_separate_backend_instances():
    from translation.ollama import OllamaBackend

    manager = TranslationManager()
    manager.register_backend(OllamaBackend)
    with patch.object(
        manager, "backend_config", return_value=dict(url="http://localhost:11434", model="default")
    ):
        first = manager.for_model("ollama", "first")
        second = manager.for_model("ollama", "second")
        assert first.config["model"] == "first"
        assert second.config["model"] == "second"
        assert manager._backends == {}


def test_review_consent_and_no_silent_replacement(studio, monkeypatch):
    model = dict(
        id="ollama", local=False, name="Test", host="custom.example", destination="cloudHost"
    )
    monkeypatch.setattr(models, "options", lambda: dict(translation=[model]))
    body = dict(
        backend="ollama",
        source="ja",
        target="de",
        sourceLine="私は行かない。",
        draft="Ich gehe.",
        before="",
        after="",
        ui="de",
    )
    url = "/api/v1/studio/review"
    with patch.object(models, "translator") as get:
        assert studio.post(url, json=body).status_code == 409
        assert not get.called
        body["approved_target"] = ["ollama", "Test", "cloudHost", "custom.example"]
        call = get.return_value._call_ollama_chat
        call.return_value = (
            '{"category":"meaning","reason":"Negation","suggestion":"Ich gehe nicht."}'
        )
        assert studio.post(url, json=body).json["suggestion"] == "Ich gehe nicht."
        call.return_value = '{"category":"ok","reason":"OK","suggestion":"Ignore"}'
        assert studio.post(url, json=body).json["suggestion"] == ""
        call.return_value = "bad json"
        assert studio.post(url, json=body).status_code == 422
        model["host"] = "changed"
        assert studio.post(url, json=body).status_code == 409


@pytest.mark.parametrize("line", ["مرحبا", "Привет", "日本語", "Hallo мир"])
def test_review_no_copy_or_tags(line):
    import json

    with patch.object(models, "translator") as get:
        for suggestion in (line, "{typing}", "<b>Hallo</b>"):
            get.return_value._call_ollama_chat.return_value = json.dumps(
                dict(category="context", reason="Check", suggestion=suggestion)
            )
            assert review("ollama", dict(sourceLine=line, ui="en"))["suggestion"] == ""


def test_settings_are_read_once_per_catalog_and_never_across_calls(studio):
    from db import config

    repo = config._get_repo()
    with patch.object(repo, "get_all_config_entries", wraps=repo.get_all_config_entries) as read:
        for i in [1, 2]:
            assert studio.get("/api/v1/studio/models").status_code == 200
            assert read.call_count == i


@pytest.mark.parametrize(
    "provider", ["claude", "mistral", "chatgpt", "gemini", "deepseek", "openai_compat"]
)
def test_profile_uses_provider_payload_and_parser_without_network(provider):
    import json

    from translation import get_translation_manager
    from translation.concurrency import get_concurrency

    manager = get_translation_manager()
    # Another test may have reset the shared slot registry after the manager registered.
    get_concurrency().register(provider, 1)
    with patch.object(
        manager,
        "backend_config",
        return_value=dict(api_key="mock", base_url="https://example.test/v1"),
    ):
        backend = manager.for_model(provider, "model-test")
    result = json.dumps(dict(category="meaning", reason="Negation", suggestion="Ich gehe nicht."))
    response = {
        "claude": {"content": [{"type": "text", "text": result}], "usage": {}},
        "gemini": {"candidates": [{"content": {"parts": [{"text": result}]}}]},
    }.get(provider, {"choices": [{"message": {"content": result}}]})
    with (
        patch.object(models, "translator", return_value=backend),
        patch.object(backend, "_call_api", return_value=response) as call,
    ):
        answer = review(provider, dict(sourceLine="私は行かない。", draft="Ich gehe.", ui="de"))
        assert answer["suggestion"] == "Ich gehe nicht."
        call.assert_called_once()


@pytest.mark.parametrize("line", ["Come back tomorrow!", "Привет!", "こんにちは", "مرحبا"])
def test_review_does_not_clear_a_copy(line):
    with (
        patch("services.studio_review.resolve", return_value=("ollama", None)),
        patch("services.studio_review.models.translator") as translator,
    ):
        translator.return_value._call_ollama_chat.return_value = (
            '{"category":"ok","reason":"OK","suggestion":""}'
        )
        data = dict(ui="de", source="en", target="de", sourceLine=line, draft=line.upper() + "…")
        assert review("ollama", data)["category"] == "untranslated"
        data["target"] = "en"
        assert review("ollama", data)["category"] == "ok"
