"""One line the model cannot deliver costs that line, not the episode (#146)."""

import pytest

from translation.base import TranslationResult

BAD = "bad line"


class _RejectsOneLine:
    """Rejects every batch that holds BAD, the way the manager reports content errors."""

    def __init__(self, content_rejected=True):
        self.content_rejected = content_rejected

    def translate_with_fallback(self, lines, *_args, **_kwargs):
        if BAD in lines:
            return TranslationResult(
                success=False,
                backend_name="none",
                error="All backends failed",
                content_rejected=self.content_rejected,
            )
        return TranslationResult(translated_lines=[f"T {x}" for x in lines], backend_name="fake")


def _scoped(manager, lines, monkeypatch):
    import translator.manager as mod

    cached = []
    monkeypatch.setattr(mod, "_get_cache_config", lambda: (False, 1.0))
    monkeypatch.setattr(mod, "_cache_batch", lambda _on, src, *_a: cached.extend(src))
    output, result = mod._translate_scoped(manager, lines, "en", "de", ["fake"], None)
    return output, result, cached


def test_the_failing_line_keeps_its_source_and_is_reported(monkeypatch):
    lines = ["one", "two", BAD, "four"]

    output, result, cached = _scoped(_RejectsOneLine(), lines, monkeypatch)

    assert output == ["T one", "T two", BAD, "T four"]
    assert result.kept_lines == [2]
    assert BAD not in cached


def test_a_backend_that_is_down_still_fails_the_file(monkeypatch):
    with pytest.raises(RuntimeError, match="batch"):
        _scoped(_RejectsOneLine(content_rejected=False), ["one", BAD], monkeypatch)


def test_a_file_that_is_mostly_rejected_still_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="kept in the source language"):
        _scoped(_RejectsOneLine(), [BAD] * 5 + ["one"], monkeypatch)


def test_a_one_line_answer_split_over_several_lines_is_joined(monkeypatch):
    from translation.llm_base import LLMResponse
    from translation.ollama import OllamaBackend

    backend = OllamaBackend()
    answer = LLMResponse(["Ich gehe", "nach Hause."], 0, 0, "m", "stop", 0)
    monkeypatch.setattr(backend, "_attempt", lambda *a, **k: answer)

    verified = backend._verify_line_count(answer, ["I'm going home."], "en", "de", None)

    assert verified.translations == ["Ich gehe nach Hause."]


def test_the_content_rejection_is_reported_by_the_manager(client, monkeypatch):
    from translation import get_translation_manager
    from translation.llm_base import LineCountMismatchError

    class _Backend:
        def translate_batch(self, *a, **k):
            raise LineCountMismatchError("2 lines after retry, expected 1")

    with client.application.app_context():
        manager = get_translation_manager()
        monkeypatch.setattr(manager, "get_backend", lambda name: _Backend())
        result = manager.translate_with_fallback(["x"], "en", "de", ["ollama"])

    assert not result.success
    assert result.content_rejected


def test_a_kept_line_reaches_the_partial_translation_report(client, tmp_path, monkeypatch):
    import translator.core as core
    from translator.srt_flow import _translate_srt

    source = tmp_path / "video.en.srt"
    source.write_text(
        "".join(
            f"{i}\n00:00:0{i},000 --> 00:00:0{i},900\nThis is spoken line number {i}.\n\n"
            for i in range(1, 6)
        ),
        encoding="utf-8",
    )

    def fake_translate(lines, **_kwargs):
        out = [f"Zeile {i}" for i in range(len(lines))]
        out[2] = lines[2]
        return out, TranslationResult(translated_lines=out, backend_name="fake", kept_lines=[2])

    monkeypatch.setattr(core._pkg(), "_translate_with_manager", fake_translate)
    monkeypatch.setattr(core._pkg(), "_get_quality_config", lambda: (False, 0, 0))

    with client.application.app_context():
        result = _translate_srt(
            str(source), str(tmp_path / "video.de.srt"), target_language="de", source_language="en"
        )

    assert result["success"], result["error"]
    assert [e["index"] for e in result["stats"]["untranslated_events"]] == [2]


def test_a_kept_line_never_enters_the_memory_through_quality_scoring(client, monkeypatch):
    import translator.quality as quality

    lines = ["Go now.", "Come on."]
    stored = []
    answers = ["Das ist eins.", lines[1]]

    monkeypatch.setattr(
        "db.translation.store_translation_cache", lambda *a, **k: stored.append(a[2])
    )
    monkeypatch.setattr(quality, "_memory_enabled", lambda: True)
    monkeypatch.setattr(quality, "_remembered_scores", lambda *a: [None, None])

    class _Manager:
        def evaluate_line_quality(self, *a):
            return 10

        def translate_with_fallback(self, *a, **k):
            return TranslationResult(success=False)

    monkeypatch.setattr("translation.get_translation_manager", lambda: _Manager())

    with client.application.app_context():
        quality._evaluate_and_retry_lines(
            lines, answers, "en", "de", ["fake"], None, 50, 1, kept={1}
        )

    assert stored == [lines[0]]
