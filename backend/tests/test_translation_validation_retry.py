"""Structural checks must apply to the lines finally delivered to the writer."""

from unittest.mock import Mock

import pytest

from tests.test_translator_core import _make_ass_file, _make_result, _make_srt_file
from translator import core
from translator.ass_flow import _translate_external_ass
from translator.quality import validate_translation_output
from translator.srt_flow import _translate_srt


@pytest.mark.parametrize(
    ("src", "target"),
    [
        ("今何時ですか", "Wie spät ist es jetzt?"),
        ("现在几点了", "Wie spät ist es?"),
        ("지금몇시야", "Wie spät ist es?"),
    ],
)
def test_compact_scripts_can_expand_into_words(src, target):
    assert validate_translation_output([src], [target]) == (True, [])
    assert not validate_translation_output([src], [target * 2])[0]


@pytest.mark.parametrize(
    ("src", "target"),
    [
        (["Hi there"], ["A response that is too long."]),
        (["今何時ですか"], ["今何時ですか今何時ですか"]),
        (["Hi there朝"], ["A much longer line."]),
        (["朝", "夜"], ["Hi"]),
        (["朝", "夜"], ["Hi", ""]),
    ],
)
def test_structural_limits_still_apply(src, target):
    assert not validate_translation_output(src, target)[0]


def _translate(folder, fmt, lines):
    if fmt == "ass":
        source = folder / "test.en.ass"
        _make_ass_file(str(source), lines)
        return _translate_external_ass(
            str(folder / "test.mkv"), str(source), target_language="de", source_language="en"
        )
    source = folder / "test.en.srt"
    _make_srt_file(str(source), lines)
    return _translate_srt(
        str(source),
        str(folder / "test.de.srt"),
        source="whisper",
        target_language="de",
        source_language="en",
    )


@pytest.mark.parametrize("fmt", ["ass", "srt"])
def test_only_bad_cached_lines_are_requested_again(app_ctx, tmp_path, monkeypatch, fmt):
    """Use the real manager with a cache that always returns the rejected answer."""
    from translator import manager

    backend = Mock()
    backend.backend_config.return_value = {}
    backend.translate_with_fallback.return_value = _make_result(["Bis bald."])
    monkeypatch.setattr(manager, "get_translation_manager", lambda: backend)
    monkeypatch.setattr(manager, "_resolve_backend_for_context", lambda *_: ("ollama", ["ollama"]))
    monkeypatch.setattr(manager, "_get_cache_config", lambda: (True, 1.0))
    monkeypatch.setattr(manager, "_store_translations_in_cache", Mock())
    nfo = Mock()
    monkeypatch.setattr("nfo_export.maybe_write_nfo", nfo)
    memory = Mock(return_value=(["Guten Morgen.", "A long explanation. " * 4], [], []))
    monkeypatch.setattr(manager, "_apply_translation_cache", memory)
    monkeypatch.setattr("translator._get_quality_config", lambda: (False, 50, 1))

    result = _translate(tmp_path, fmt, ["Good morning.", "See you."])
    assert result["success"], result
    assert not result["stats"]["quality_warnings"]
    assert nfo.call_args.args[1]["translation_backend"] == "ollama"
    memory.assert_called_once()
    backend.translate_with_fallback.assert_called_once()
    assert backend.translate_with_fallback.call_args.args[:3] == (["See you."], "en", "de")
    assert backend.translate_with_fallback.call_args.kwargs["lookback"] == ["Good morning."]


@pytest.mark.parametrize("fmt", ["ass", "srt"])
@pytest.mark.parametrize("fixed", [True, False])
def test_review_changes_final_validation(app_ctx, tmp_path, monkeypatch, fmt, fixed):
    good = ["Guten Morgen."]
    bad = ["Eine sehr lange Erklärung. " * 6]
    initial, final = (bad, good) if fixed else (good, bad)
    manager = Mock(return_value=(initial, _make_result(initial)))
    monkeypatch.setattr("translator._translate_with_manager", manager)
    monkeypatch.setattr("translator._get_quality_config", lambda: (True, 50, 1))
    monkeypatch.setattr(core, "_evaluate_and_retry_lines", Mock(return_value=(final, [90])))
    result = _translate(tmp_path, fmt, ["Good morning."])
    if fmt == "srt" and not fixed:
        assert not result["success"]
        assert not (tmp_path / "test.de.srt").exists()
    else:
        assert result["success"], result
        warnings = result["stats"]["quality_warnings"]
        assert any("Output too long" in warning for warning in warnings) is not fixed
    # One fresh attempt returning the very same text is enough.
    assert manager.call_count == (2 if fixed else 1)


def test_two_distant_retries_receive_their_own_context(app_ctx, monkeypatch):
    from translator import manager

    backend = Mock()
    backend.translate_with_fallback.side_effect = lambda lines, *args, **kwargs: _make_result(
        ["Antwort."] * len(lines)
    )
    monkeypatch.setattr(manager, "_get_cache_config", lambda: (False, 1.0))
    source = ["Who?", "My friend.", "Time passed.", "When?"]
    out, _ = manager._translate_scoped(
        backend,
        source,
        "en",
        "de",
        ["ollama"],
        None,
        retry_from=[None, "Mein Freund.", "Zeit verging.", None],
    )
    assert out == ["Antwort.", "Mein Freund.", "Zeit verging.", "Antwort."]
    calls = backend.translate_with_fallback.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs["lookahead"][0] == source[1]
    assert calls[1].kwargs["lookback"][-1] == source[2]


@pytest.mark.parametrize("bad", ["", "あしたですか"])
def test_auto_retries_missing_speech_without_touching_a_valid_expansion(app_ctx, monkeypatch, bad):
    from translator.quality import translate_and_review

    # Short calls can be longer in the target language. The document is
    # within bounds and only the fourth line needs a fresh translation.
    source = ["今", "もうすぐ雨が降るかもしれません", "大丈夫だと思いますよ", "あしたですか"]
    lines = ["Jetzt", "Vielleicht regnet es gleich.", "Es wird schon gut gehen.", bad]
    fixed = [*lines[:-1], "Morgen?"]
    model = Mock(side_effect=[(lines, _make_result(lines)), (fixed, _make_result(fixed))])
    monkeypatch.setattr("translator._translate_with_manager", model)
    monkeypatch.setattr("translator._get_quality_config", lambda: (False, 50, 1))
    review = translate_and_review(source, "ja", "de", None, None, fmt="srt", speech=True)
    assert review.valid and review.lines == fixed
    assert model.call_args.kwargs["retry_from"] == [*lines[:-1], None]


def test_short_cross_script_echo_is_not_replayed_as_a_translation():
    from translator.quality import reusable_answer

    assert not reusable_answer("あしたですか", "あしたですか", "ja", "de")
    assert reusable_answer("OK", "OK", "ja", "de")
    assert reusable_answer("2025", "2025", "ja", "de")


def test_latin_credits_in_a_japanese_source_can_stay_latin_in_arabic():
    from translator.quality import reusable_answer

    assert reusable_answer("Studio Example", "Studio Example", "ja", "ar")
