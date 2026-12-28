"""Japanese dialogue and legitimate Han characters in Ollama requests."""

from unittest.mock import patch

import pytest

from translation.llm_base import LLMResponse
from translation.ollama import OllamaBackend


@pytest.mark.parametrize(
    ("chat", "source", "target"), [("true", "ja", "de"), ("false", "jpn", "fr")]
)
def test_gemma_preserves_wrapped_names_in_scene_and_approved_glossary(chat, source, target):
    model = OllamaBackend(model="gemma3:12b", use_chat_api=chat)
    lines = [r"私の名前はサキ\Nナです。", "よろしく。"]
    messages = model._assemble_messages(
        lines,
        source,
        target,
        [
            {"source_term": "サキナ", "target_term": "Sakina", "approved": 1},
            {"source_term": "サキナ", "target_term": "Unapproved", "approved": 0},
        ],
        lookback=[r"サキ\Nナさん？"],
        lookahead=[r"サキ\nナだって？"],
    )
    text = messages[-1]["content"]
    assert "Before: サキナさん？" in text and "After: サキナだって？" in text
    assert "Glossary: サキナ → Sakina" in text and "Unapproved" not in text
    assert "transcribe" in text.lower() and "fragments" in text
    assert text.endswith("1: 私の名前はサキナです。\n2: よろしく。")
    assert lines[0] == r"私の名前はサキ\Nナです。"


def test_japanese_wrap_handling_preserves_turns_complex_layout_and_latin_words():
    model = OllamaBackend(model="gemma3:12b")
    lines = [r"金\N– 土", r"朝\N昼\N夜", r"Blue\Nsky"]
    text = model._assemble_messages(lines, "ja", "de", None)[-1]["content"]
    assert text.endswith("1: 金\\N– 土\n2: 朝\\N昼\\N夜\n3: Blue sky")
    model.config["model"] = "custom-v8"
    text = model._assemble_messages([r"山\N道"], "ja", "de", None)[-1]["content"]
    assert text.endswith(r"山\N道")


def _response(lines):
    return LLMResponse(
        translations=lines,
        tokens_in=1,
        tokens_out=1,
        model="test",
        finish_reason="stop",
        raw_latency_ms=0,
    )


@pytest.mark.parametrize("target", ["ja", "jpn", "ko", "zh", "zht", "zh-Hans"])
def test_legitimate_han_characters_do_not_trigger_a_second_request(target):
    model = OllamaBackend(model="gemma3:12b")
    valid = _response(["東京"])
    with patch.object(model, "_attempt", return_value=_response(["Tokyo"])) as attempt:
        assert model._verify_line_count(valid, ["Tokyo"], "en", target, None) is valid
    attempt.assert_not_called()


def test_japanese_translation_still_retries_a_missing_line():
    model = OllamaBackend(model="gemma3:12b")
    with patch.object(model, "_attempt", return_value=_response(["東京", "京都"])) as attempt:
        result = model._verify_line_count(_response(["東京"]), ["Tokyo", "Kyoto"], "en", "ja", None)
    attempt.assert_called_once()
    assert result.translations == ["東京", "京都"] and result.tokens_in == 2


def test_default_prompt_uses_actual_numbers_without_an_echoable_placeholder():
    model = OllamaBackend(model="gemma3:12b")
    text = model._assemble_messages(["雨だ。", "走ろう。"], "ja", "de", None)[-1]["content"]
    assert "N: translation" not in text
    assert "same number" in text and "colon" in text
    assert text.endswith("1: 雨だ。\n2: 走ろう。")
