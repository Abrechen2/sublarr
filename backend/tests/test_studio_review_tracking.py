"""Studio proofreading must go through the shared LLM base path (#122).

A paid review call has to hold the backend's concurrency slot and leave a
translation event with its cost, like every translation batch does.
"""

import json
from decimal import Decimal

import pytest

_ANSWER = json.dumps({"category": "ok", "reason": "fine", "suggestion": ""})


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


def _backend(slot_seen):
    from translation.concurrency import get_concurrency, reset_for_tests
    from translation.llm_base import LLMBackend, LLMResponse

    reset_for_tests()
    get_concurrency().register("fake_review", 1)

    class FakeReview(LLMBackend):
        name = "fake_review"
        display_name = "Fake review"
        default_model = "fake-1"
        config_fields = []
        cost_per_1m_tokens_in = Decimal("3.00")
        cost_per_1m_tokens_out = Decimal("15.00")

        def _build_request(self, messages, max_tokens):
            return {"messages": messages, "max_tokens": max_tokens}

        def _call_api(self, payload, timeout_s):
            # With a limit of 1, a free slot here means the call bypassed it.
            sem = get_concurrency()._semaphores[self.name]
            free = sem.acquire(blocking=False)
            if free:
                sem.release()
            slot_seen.append(not free)
            return {"text": _ANSWER}

        def _parse_response(self, raw):
            return LLMResponse(
                translations=[raw["text"]],
                tokens_in=30,
                tokens_out=40,
                model="fake-1",
                finish_reason="stop",
                raw_latency_ms=1,
            )

        def health_check(self):
            return (True, "ok")

        def get_config_fields(self):
            return []

    return FakeReview()


def test_paid_review_holds_slot_and_records_cost_event(app, monkeypatch):
    from services import studio_review

    slot_seen: list[int] = []
    backend = _backend(slot_seen)
    monkeypatch.setattr(studio_review.models, "translator", lambda name: backend)
    monkeypatch.setattr(studio_review, "resolve", lambda name: ("claude", None))

    data = {"ui": "en", "sourceLine": "Hello", "draft": "Hallo", "source": "en", "target": "de"}
    with app.app_context():
        result = studio_review.review("claude", data)

    assert result["category"] == "ok"
    assert slot_seen == [True], "the API call must run inside the backend's concurrency slot"

    from db.models.translation import TranslationEvent
    from extensions import db

    with app.app_context():
        row = db.session.query(TranslationEvent).filter_by(backend="fake_review").one()
        assert row.status == "ok"
        assert row.cost_estimate_micro_usd == 690
