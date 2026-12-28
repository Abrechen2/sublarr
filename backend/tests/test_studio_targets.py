from unittest.mock import patch

import pytest

from services import studio_models as models
from services.studio_targets import approved, destination, translation_target


@pytest.mark.parametrize(
    ("url", "kind", "host"),
    [
        ("https://user:pass@remote.example:9090/v1?key=x", "cloudHost", "remote.example:9090"),
        ("http://[::1]:11434", "localHost", "[::1]:11434"),
        ("http://192.168.1.1", "networkHost", "192.168.1.1"),
        ("invalid", "unknownHost", ""),
    ],
)
def test_location(url, kind, host):
    assert destination(url) == dict(host=host, destination=kind, local=kind == "localHost")


def test_external_consent_binds_model_and_host():
    entry = dict(
        id="libretranslate",
        name="LibreTranslate",
        **translation_target("libretranslate", dict(url="https://test.example")),
    )
    assert not approved(entry, {})
    body = dict(approved_target=["libretranslate", "LibreTranslate", "cloudHost", "test.example"])
    assert approved(entry, body)
    assert not approved(entry | dict(host="other.example"), body)
    assert translation_target("openai_compat", dict(base_url="http://127.0.0.1:8082/v1"))["local"]


def test_small_host_and_vad(monkeypatch):
    monkeypatch.setattr(models, "_active", None)
    with patch("pathlib.Path.read_text", return_value=str(1024**3)):
        tiny = models.speech_backend("local:tiny")
        assert tiny is models.speech_backend("local:tiny", False)
        assert tiny.config["vad_filter"] == "false"
        with pytest.raises(MemoryError):
            models.speech_backend("local:small")
    with patch("pathlib.Path.read_text", return_value=str(2 * 1024**3)):
        assert models.speech_backend("local:small") is not tiny


def test_missing_destination_is_not_local():
    assert not approved({"id": "unconfigured"}, {})
    assert not approved({"id": "unconfigured", "local": False}, {})
    assert not approved({"local": "false"}, {})
    assert approved({"local": True}, {})


@pytest.mark.parametrize(("size", "blocked"), [("tiny", False), ("small", True), ("medium", True)])
def test_configured_whisper_also_obeys_container_limit(monkeypatch, size, blocked):
    from whisper import faster_whisper_backend

    monkeypatch.setattr("translator._helpers._is_whisper_enabled", lambda: True)
    monkeypatch.setattr(faster_whisper_backend, "HAS_FASTER_WHISPER", True)
    with (
        patch.object(models, "get_whisper_manager") as speech,
        patch.object(models, "get_translation_manager"),
        patch("pathlib.Path.read_text", return_value=str(1024**3)),
    ):
        speech.return_value.get_all_backends.return_value = [
            dict(name="faster_whisper", configured=True, display_name="Whisper")
        ]
        speech.return_value.backend_config.return_value = dict(model_size=size)
        assert models.options()["speech"][-1]["blocked"] is blocked


def test_empty_ollama_overrides_show_real_fallback_host_and_model():
    from translation import TranslationManager
    from translation.ollama import OllamaBackend

    with (
        patch("config.get_settings") as settings,
        patch(
            "db.config.get_all_config_entries",
            return_value={"backend.ollama.url": "", "backend.ollama.model": ""},
        ),
    ):
        settings.return_value.ollama_url = "https://my-model.example:11434"
        settings.return_value.ollama_model = "configured-model"
        effective = TranslationManager().backend_config("ollama")
        real = OllamaBackend(url="", model="")
        assert effective["model"] == real.config["model"] == "configured-model"
        assert effective["url"] == real.config["url"]
        assert translation_target("ollama", effective)["host"] == "my-model.example:11434"
