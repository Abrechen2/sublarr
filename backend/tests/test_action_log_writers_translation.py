"""translate_file records each written translation once (package C)."""

from __future__ import annotations

import json

import pytest


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _ok(output_path, **stats):
    return {
        "success": True,
        "output_path": output_path,
        "stats": {"translated": 120, "backend_name": "ollama", "source": "embedded_ass", **stats},
        "error": None,
    }


@pytest.fixture
def fake_flow(monkeypatch):
    import translator.core as core

    box = {}

    def _fake(mkv_path, **_kw):
        return box["result"]

    monkeypatch.setattr(core, "_translate_file", _fake)
    return box


def test_translation_records_translated(app_ctx, fake_flow):
    from services.action_log import action_trigger
    from translator import translate_file

    out = "/media/tv/Frieren/Season 01/Frieren - S01E02.de.ass"
    fake_flow["result"] = _ok(out)
    with action_trigger("manual"):
        translate_file("/media/tv/Frieren/Season 01/Frieren - S01E02.mkv")

    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "translated"
    assert row.status == "success"
    assert row.file_path == out
    assert row.language == "de"
    assert row.triggered_by == "manual"
    assert row.subject_title == "Frieren"
    assert row.undo_kind is None
    assert json.loads(row.params_json) == {"backend": "ollama", "lines": 120}


def test_force_is_a_retranslation(app_ctx, fake_flow):
    from translator import translate_file

    fake_flow["result"] = _ok("/media/tv/X/X - S01E01.de.srt")
    translate_file("/media/tv/X/X - S01E01.mkv", force=True)
    assert [r.action for r in _rows()] == ["retranslated"]


def test_untranslated_lines_make_it_a_warning(app_ctx, fake_flow):
    from translator import translate_file

    events = [{"index": 1, "reason": "drawing", "start_ms": 0, "text": "x"}]
    fake_flow["result"] = _ok(
        "/media/tv/X/X - S01E01.de.ass", untranslated=1, untranslated_events=events
    )
    translate_file("/media/tv/X/X - S01E01.mkv")
    row = _rows()[0]
    assert row.status == "warning"
    assert json.loads(row.params_json)["untranslated"] == 1
    assert json.loads(row.details_json)["reason"] == "drawing"


@pytest.mark.parametrize(
    "result",
    [
        {"success": True, "output_path": None, "stats": {"skipped": True, "reason": "x"}},
        {"success": True, "output_path": "/m/a.de.ass", "stats": {"skipped": True}},
        {"success": False, "output_path": None, "stats": {}, "error": "boom"},
        {"success": True, "output_path": None, "stats": {"source": "whisper"}},
    ],
)
def test_skips_failures_and_handoffs_record_nothing(app_ctx, fake_flow, result):
    from translator import translate_file

    fake_flow["result"] = result
    translate_file("/media/tv/X/X - S01E01.mkv")
    assert _rows() == []


def test_action_trigger_scope_ends_with_the_block(app_ctx):
    from services.action_log import action_trigger, record_action

    with action_trigger("automation"):
        record_action("translated", subject_title="A")
    record_action("translated", subject_title="B")
    assert [r.triggered_by for r in _rows()] == ["automation", None]


def test_background_work_keeps_the_trigger_of_the_request(app_ctx):
    """A request handing work to submit_background records it as manual, not unknown."""
    from services.action_log import record_action
    from services.background_tasks import submit_background

    app = app_ctx

    def _run():
        with app.app_context():
            record_action("translated", subject_title="A")

    with app.test_request_context("/api/v1/translate"):
        future = submit_background(_run)
    future.result(timeout=10)
    with app.test_request_context("/api/v1/webhook/sonarr"):
        submit_background(_run).result(timeout=10)
    submit_background(_run).result(timeout=10)
    assert [r.triggered_by for r in _rows()] == ["manual", "webhook", None]


def test_a_flow_called_directly_records_and_inside_translate_file_does_not(app_ctx, monkeypatch):
    """The wanted search calls the file flows directly; translate_file calls them too.
    Either way exactly one row per translation."""
    import translator.core as core
    from translator.action_record import records_translation

    out = "/media/tv/X/X - S01E01.de.srt"

    @records_translation
    def flow(mkv_path):
        return _ok(out)

    flow("/media/tv/X/X - S01E01.mkv")
    assert len(_rows()) == 1

    monkeypatch.setattr(core, "_translate_file", lambda mkv_path, **_kw: flow(mkv_path))
    core.translate_file("/media/tv/X/X - S01E01.mkv")
    assert len(_rows()) == 2


def test_the_public_flows_are_decorated():
    import translator.ass_flow as ass_flow
    import translator.srt_flow as srt_flow

    for fn in (ass_flow._translate_external_ass, srt_flow.translate_srt_from_file):
        assert fn.__module__.startswith("translator.") and hasattr(fn, "__wrapped__")
