"""Line review must respect the same settings, memory and guards as the batches."""

from unittest.mock import Mock, patch

import pytest

from tests.test_translator_core import _make_result
from translator import manager
from translator.cache import _apply_translation_cache, _store_translations_in_cache
from translator.quality import _evaluate_and_retry_lines, _remember_score, translate_and_review


@pytest.mark.parametrize("enabled", [True, False])
def test_review_uses_current_glossary_and_context_only_when_enabled(app_ctx, monkeypatch, enabled):
    from config import get_settings
    from db.translation import lookup_quality_scores
    from translation.memory_scope import memory_scope

    settings = get_settings()
    monkeypatch.setattr(settings, "translation_context_enabled", enabled)
    monkeypatch.setattr(settings, "translation_context_lookback_lines", 1)
    monkeypatch.setattr(settings, "translation_context_lookahead_lines", 0)
    monkeypatch.setattr(settings, "translation_memory_enabled", True)
    monkeypatch.setattr(settings, "glossary_enabled", True)
    monkeypatch.setattr("translator._get_quality_config", lambda: (True, 50, 1))
    monkeypatch.setattr(manager, "_get_cache_config", lambda: (True, 1.0))
    monkeypatch.setattr(manager, "_resolve_backend_for_context", lambda *_: ("ollama", ["ollama"]))
    monkeypatch.setattr(
        "translator.core._resolve_backend_for_context", lambda *_: ("ollama", ["ollama"])
    )
    terms = [{"source_term": "春", "target_term": "Haru", "approved": 1}]
    glossary = Mock(
        return_value=[*terms, {"source_term": "月", "target_term": "Tsuki", "approved": 0}]
    )
    monkeypatch.setattr("db.translation.get_merged_glossary_for_series", glossary)
    backend = Mock()
    backend.backend_config.return_value = {"model": "demo"}
    backend.translate_with_fallback.side_effect = [
        _make_result(["Wo ist sie?", "Da hinten.", "Frühling!", "Sehr gut."]),
        _make_result(["Haru!"]),
    ]
    backend.evaluate_line_quality.side_effect = [90, 90, 20, 95, 90]
    monkeypatch.setattr(manager, "get_translation_manager", lambda: backend)
    monkeypatch.setattr("translation.get_translation_manager", lambda: backend)

    source = ["どこにいるの？", "あそこだよ", "春さん！", "とてもいい"]
    first = translate_and_review(source, "ja", "de", None, 71, fmt="srt")
    assert first.lines[2] == "Haru!"
    retry = backend.translate_with_fallback.call_args
    assert retry.args == ([source[2]], "ja", "de", ["ollama"], terms)
    assert retry.kwargs.get("lookback") == ([source[1]] if enabled else None)
    assert not retry.kwargs.get("lookahead")
    assert glossary.call_args.args == (71, "de")
    with memory_scope(backend, ["ollama"], terms, 71):
        assert lookup_quality_scores("ja", "de", [source[2]]) == [("Haru!", 95)]
    assert lookup_quality_scores("ja", "de", [source[2]]) == [(None, None)]
    with memory_scope(backend, ["ollama"], terms, 72):
        assert lookup_quality_scores("ja", "de", [source[2]]) == [(None, None)]

    again = translate_and_review(source, "ja", "de", None, 71, fmt="srt")
    assert again.lines == first.lines and again.scores == first.scores
    assert backend.translate_with_fallback.call_count == 2
    assert backend.evaluate_line_quality.call_count == 5


@pytest.mark.parametrize(
    "unsafe",
    [
        "",
        "Here is the translation:",
        r"{\p1}m 0 0",
        "Ein sehr langer Satz. " * 8,
        "見知らぬ場所にある、とても大きな古い図書館で会いましょう。",
    ],
)
def test_neither_quality_nor_cache_accepts_bad_answers(unsafe, monkeypatch):
    src, translated = "See you.", "Bis bald."
    backend = Mock()
    backend.translate_with_fallback.return_value = _make_result([unsafe])
    backend.evaluate_line_quality.side_effect = [15, 99]
    monkeypatch.setattr("translation.get_translation_manager", lambda: backend)
    monkeypatch.setattr("translator.quality._memory_enabled", lambda: True)
    with (
        patch("db.translation.lookup_translation_cache", return_value=unsafe),
        patch("db.translation.lookup_quality_scores", return_value=[(None, None)]),
        patch("db.translation.store_translation_cache") as store,
    ):
        final, _ = _evaluate_and_retry_lines(
            [src], [translated], "en", "de", ["ollama"], None, 50, 1
        )
        assert final == [translated]
        assert backend.evaluate_line_quality.call_count == 1
        store.reset_mock()
        _remember_score("en", "de", src, unsafe, 90)
        _store_translations_in_cache([src], [unsafe], "en", "de")
        store.assert_not_called()
        assert _apply_translation_cache([src], "en", "de", 1) == ([None], [0], [src])


@pytest.mark.parametrize("reply", [["Bis später.", "Noch etwas."], ["Bis bald."]])
def test_review_does_not_score_a_wrong_count_or_identical_reply(reply, monkeypatch):
    backend = Mock()
    backend.translate_with_fallback.return_value = _make_result(reply)
    backend.evaluate_line_quality.side_effect = [15, 99]
    monkeypatch.setattr("translation.get_translation_manager", lambda: backend)
    monkeypatch.setattr("translator.quality._memory_enabled", lambda: False)
    final, _ = _evaluate_and_retry_lines(
        ["See you."], ["Bis bald."], "en", "de", ["ollama"], None, 50, 2
    )
    assert final == ["Bis bald."]
    assert backend.translate_with_fallback.call_count == 1
    assert backend.evaluate_line_quality.call_count == 1
