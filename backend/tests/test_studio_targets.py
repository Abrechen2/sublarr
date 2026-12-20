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
