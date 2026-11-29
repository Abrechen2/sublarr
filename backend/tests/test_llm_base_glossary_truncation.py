"""LLMBackend: glossary selection per batch and truncated answers (GitHub #258)."""

from decimal import Decimal

import pytest

from tests.test_llm_base import _FakeLLM


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_DB_PATH", str(tmp_path / "app.db"))
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    from extensions import db as sa_db

    with app.app_context():
        sa_db.create_all()
    yield app


def _build(finish_reasons):
    """Backend whose n-th answer carries ``finish_reasons[n]`` (last one repeats)."""
    from translation.concurrency import get_concurrency, reset_for_tests
    from translation.llm_base import LLMBackend

    reset_for_tests()
    get_concurrency().register("fake_llm", 2)

    class TruncLLM(_FakeLLM, LLMBackend):
        cost_per_1m_tokens_in = Decimal("3.00")
        cost_per_1m_tokens_out = Decimal("15.00")

        def __init__(self):
            super().__init__()
            self.max_tokens_seen = []

        def _build_request(self, messages, max_tokens):
            self.max_tokens_seen.append(max_tokens)
            return super()._build_request(messages, max_tokens)

        def _parse_response(self, raw):
            resp = super()._parse_response(raw)
            idx = min(self.parse_calls - 1, len(finish_reasons) - 1)
            resp.finish_reason = finish_reasons[idx]
            return resp

    return TruncLLM()


# --- glossary -------------------------------------------------------------


def _system(backend, lines, entries):
    msgs = backend._assemble_messages(
        lines=lines,
        source_lang="en",
        target_lang="de",
        glossary_entries=entries,
        strict=False,
    )
    return msgs[0]["content"]


def test_glossary_only_sends_terms_that_occur_in_the_batch(app):
    with app.app_context():
        backend = _build(["stop"])
        system = _system(
            backend,
            ["Hello Onii-sama, where is the Shinigami?"],
            [
                {"source_term": "Onii-sama", "target_term": "Bruder"},
                {"source_term": "shinigami", "target_term": "Todesgott"},
                {"source_term": "Hokage", "target_term": "Hokage"},
            ],
        )
    assert "Onii-sama -> Bruder" in system
    assert "shinigami -> Todesgott" in system
    assert "Hokage" not in system


def test_glossary_omitted_when_no_term_occurs(app):
    with app.app_context():
        backend = _build(["stop"])
        system = _system(
            backend, ["nothing here"], [{"source_term": "Hokage", "target_term": "Hokage"}]
        )
    assert "Glossary" not in system


def test_glossary_capped_per_batch(app):
    from translation.llm_utils import MAX_GLOSSARY_TERMS_PER_BATCH

    entries = [{"source_term": f"term{i:03d}", "target_term": f"t{i}"} for i in range(100)]
    line = " ".join(e["source_term"] for e in entries)
    with app.app_context():
        backend = _build(["stop"])
        system = _system(backend, [line], entries)
    glossary = next(p for p in system.split("\n\n") if p.startswith("Glossary: "))
    assert glossary.count(" -> ") == MAX_GLOSSARY_TERMS_PER_BATCH


# --- truncated answers ----------------------------------------------------


@pytest.mark.parametrize("reason", ["length", "max_tokens", "MAX_TOKENS"])
def test_truncated_answer_retried_with_larger_cap(app, reason):
    with app.app_context():
        backend = _build([reason, "stop"])
        result = backend.translate_batch(["a", "b", "c"], source_lang="en", target_lang="de")
    assert result.success is True
    assert backend.call_calls == 2
    assert backend.max_tokens_seen[1] == 2 * backend.max_tokens_seen[0]


def test_truncated_twice_raises_content_error(app):
    from translation.base import TranslationContentError
    from translation.llm_base import TruncatedResponseError

    with app.app_context():
        backend = _build(["length"])
        with pytest.raises(TruncatedResponseError) as exc:
            backend.translate_batch(["a", "b", "c"], source_lang="en", target_lang="de")
    # A content error makes the manager halve the batch instead of tripping
    # the backend's circuit breaker.
    assert isinstance(exc.value, TranslationContentError)
    assert backend.call_calls == 2


def test_normal_stop_makes_one_call(app):
    with app.app_context():
        backend = _build(["stop"])
        backend.translate_batch(["a", "b", "c"], source_lang="en", target_lang="de")
    assert backend.call_calls == 1
