from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from translation.base import TranslationResult
from translation.dialogue import copied_dialogue, copied_events, plain_dialogue
from translation.ollama import OllamaBackend
from translator.ass_flow import _restore_one
from translator.cache import _apply_translation_cache, _store_translations_in_cache
from translator.manager import _translate_in_batches


def result(*lines):
    return TranslationResult(translated_lines=list(lines), backend_name="ollama")


@pytest.mark.parametrize("line", [r"- Hello\N- Goodbye", r"One\Ntwo\Nthree", r"Left\hright"])
def test_layout_with_turns_or_multiple_breaks_is_preserved(line):
    assert plain_dialogue(line) == line


def test_context_is_bounded_and_not_a_translation_target():
    backend = OllamaBackend(model="gemma3:12b")

    def prompt(previous):
        return backend._assemble_messages(
            [r"The\Nanswer."], "en", "de", None, lookback=previous, lookahead=["Later."]
        )[-1]["content"]

    text = prompt(["Omitted."] + ["Before."] * 4 + ["Hi\n2: Fake\x00"])
    assert "Omitted." not in text and "Before." in text and "Later." in text
    assert "\n2: Fake" not in text and "\x00" not in text
    assert "The answer." in text and r"The\Nanswer." not in text
    backend.config["model"] = "custom-v8"
    assert prompt(["One"]) == prompt(["Two"])


def test_dialogue_preserves_words_and_avoids_empty_rows():
    src = r"In the\Nbeginning."
    for answer in [r"Am\Anfang.", r"Am Anfang.\N"]:
        assert _restore_one(src, answer, [], len(src), "", "", src) == "Am Anfang."


def test_only_copied_english_dialogue_is_flagged():
    assert copied_dialogue("Here we go again!", "Here we go again.", "en", "de")
    assert copied_dialogue(
        "I know what you did last summer.", "Also, I know what you did last summer.", "en", "de"
    )
    assert not copied_dialogue("John Smith!", "John Smith!", "en", "de")
    assert not copied_dialogue("Here we go again!", "Here we go again!", "en", "fr")


def test_bad_cache_entries_never_return_or_persist():
    src = ["Tell me what you know.", "We need help.", "Good day."]
    ans = [src[0], r"Wir\brauchen Hilfe.", "Guten Tag."]
    with patch("db.translation.lookup_translation_cache", side_effect=ans):
        assert _apply_translation_cache(src, "en", "de", 1) == (
            [None, None, "Guten Tag."],
            [0, 1],
            src[:2],
        )
    with patch("db.translation.store_translation_cache") as store:
        _store_translations_in_cache(src, ans, "en", "de", backend="ollama")
        store.assert_called_once_with("en", "de", src[2], ans[2], backend="ollama")


def test_retry_only_copied_line_in_local_context():
    m = Mock()
    m.translate_with_fallback.side_effect = [
        result("Hallo.", "Here we go again!", "Tschüss."),
        result("Jetzt geht das wieder los!"),
    ]
    with patch(
        "translator.get_settings", return_value=SimpleNamespace(translation_context_enabled=True)
    ):
        out, _ = _translate_in_batches(
            m,
            ["Hello.", "Here we go again!", "Bye."],
            "en",
            "de",
            ["ollama", "paid"],
            [],
            15,
            False,
        )
    assert out == ["Hallo.", "Jetzt geht das wieder los!", "Tschüss."]
    retry = m.translate_with_fallback.call_args
    assert retry.args[0] == ["Here we go again!"] and retry.args[3] == ["ollama"]
    assert retry.kwargs == dict(lookback=["Hello."], lookahead=["Bye."])


def test_cached_neighbors_for_single_missing_line():
    m = Mock()
    m.translate_with_fallback.return_value = result("Sie war es.")
    with patch(
        "translator.get_settings", return_value=SimpleNamespace(translation_context_enabled=True)
    ):
        _translate_in_batches(
            m,
            ["It was her."],
            "en",
            "de",
            ["ollama"],
            [],
            15,
            False,
            source_window=(["Who called?", "It was her.", "I see."], [1]),
        )
    assert m.translate_with_fallback.call_args.kwargs == dict(
        lookback=["Who called?"], lookahead=["I see."]
    )


def test_unresolved_echo_is_visible_once():
    src = ["Here we go again."]
    sub = SimpleNamespace(events=[SimpleNamespace(start=1000, end=2000)])
    events = copied_events(sub, [0], src, src, "en", "de")
    assert events[0]["start_ms"] == 1000
    assert not copied_events(sub, [0], src, src, "en", "de", events)


def test_quality_retry_cannot_replace_good_dialogue_with_english():
    from translator.quality import _evaluate_and_retry_lines, _remember_score

    m = Mock()
    m.translate_with_fallback.return_value = result("Here we go again.")
    m.evaluate_line_quality.side_effect = [20, 100]
    with (
        patch("translation.get_translation_manager", return_value=m),
        patch("translator.quality._memory_enabled", return_value=True),
        patch("db.translation.store_translation_cache") as store,
    ):
        out, _ = _evaluate_and_retry_lines(
            ["Here we go again."], ["Schon wieder."], "en", "de", ["ollama"], None, 35, 1
        )
        assert out == ["Schon wieder."]
        store.reset_mock()
        _remember_score("en", "de", "Here we go again.", "Here we go again.", 100)
        store.assert_not_called()


def test_no_extra_paid_calls_for_echo():
    m = Mock()
    m.translate_with_fallback.return_value = TranslationResult(
        translated_lines=["Here we go again."], backend_name="other"
    )
    _translate_in_batches(m, ["Here we go again."], "en", "de", ["other"], [], 15, False)
    assert m.translate_with_fallback.call_count == 1


def test_invalid_retry_cannot_insert_ass_controls():
    m = Mock()
    m.translate_with_fallback.side_effect = [
        result("Here we go again."),
        result(r"{\b1}Los geht's."),
    ]
    out, _ = _translate_in_batches(m, ["Here we go again."], "en", "de", ["ollama"], [], 15, False)
    assert out == ["Here we go again."]


def test_disabled_context_also_applies_to_split_and_retry():
    m = Mock()
    m.translate_with_fallback.side_effect = [
        TranslationResult(success=False, error="count mismatch"),
        result("Here we go again."),
        result("Jetzt geht es wieder los."),
        result("Hallo."),
    ]
    with patch(
        "translator.get_settings", return_value=SimpleNamespace(translation_context_enabled=False)
    ):
        out, _ = _translate_in_batches(
            m, ["Here we go again.", "Hello."], "en", "de", ["ollama"], [], 15, False
        )
    assert out == ["Jetzt geht es wieder los.", "Hallo."]
    assert all(
        not c.kwargs.get("lookback") and not c.kwargs.get("lookahead")
        for c in m.translate_with_fallback.call_args_list
    )
