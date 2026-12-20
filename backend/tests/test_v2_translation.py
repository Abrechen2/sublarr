from unittest.mock import Mock

import pytest

from translator.core import _only_target_audio


@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        ([], False),
        (["ger", "deu"], True),
        (["deu", "eng"], False),
        (["und"], False),
        (["de", None], False),
    ],
)
def test_only_target_audio(languages, expected):
    probe = {"streams": [{"codec_type": "audio", "tags": {"language": lang}} for lang in languages]}
    assert _only_target_audio(probe, "de") == expected


def test_model_and_glossary_isolate_exact_and_fuzzy_memory(app_ctx):
    from db.translation import lookup_translation_cache, store_translation_cache
    from translation.memory_scope import memory_scope

    manager = Mock()
    manager.backend_config.return_value = {"model": "first"}

    def lookup():
        return lookup_translation_cache("ja", "en", "こんにちは", 0.6)

    with memory_scope(manager, ["ollama"], [], 1):
        store_translation_cache("ja", "en", "こんにちは", "Hello")
        assert lookup() == "Hello"
    with memory_scope(manager, ["ollama"], [{"name": "new"}], 1):
        assert lookup() is None
    manager.backend_config.return_value = {"model": "second"}
    with memory_scope(manager, ["ollama"], [], 1):
        assert lookup() is None
