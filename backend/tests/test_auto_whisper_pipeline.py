"""A transcript is a candidate source, never a successful wanted download by itself."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.test_translator_core import _make_result
from translator import core
from whisper import audio
from whisper.base import TranscriptionResult
from whisper.queue import WhisperQueue

SRT = (
    "1\n00:00:01,000 --> 00:00:03,000\nこんにちは\n\n2\n00:00:05,000 --> 00:00:07,000\n元気ですか\n"
)


@pytest.fixture
def pipeline(app_ctx, tmp_path, monkeypatch):
    from db.config import save_config_entry
    from whisper import WhisperManager

    video = tmp_path / "test.mkv"
    video.touch()
    for key in ["whisper_enabled", "whisper_auto_fallback"]:
        save_config_entry(key, "true")
    save_config_entry("whisper_backend", "test")
    save_config_entry("whisper_fallback_min_score", "60")
    monkeypatch.setattr("translator.get_media_streams", lambda _: {"streams": []})
    monkeypatch.setattr("translator.select_best_subtitle_stream", lambda *a, **k: None)
    monkeypatch.setattr(core, "_search_providers_for_target_ass", lambda *a, **k: None)
    monkeypatch.setattr(
        core, "_search_providers_for_source_sub", lambda *a, **k: (None, None, 0, None)
    )
    monkeypatch.setattr(core, "detect_existing_target_for_lang", lambda *a, **k: None)
    monkeypatch.setattr(core, "find_external_source_sub", lambda *a, **k: None)
    monkeypatch.setattr(core, "_only_target_audio", lambda *a, **k: False)
    monkeypatch.setattr("translator.jobs._notify_integrations", Mock())
    monkeypatch.setattr("translator.jobs._record_config_hash_for_result", Mock())
    monkeypatch.setattr("translator.srt_flow.sparse_source_reason", lambda *a, **k: None)
    monkeypatch.setattr("translator._get_quality_config", lambda: (False, 50, 2))
    texts = ["Guten Morgen.", "Wie geht es dir?"]
    translator = Mock(return_value=(texts, _make_result(texts)))
    monkeypatch.setattr("translator._translate_with_manager", translator)
    monkeypatch.setattr("whisper.queue.extract_audio_to_wav", Mock())
    track = {"language": "jpn", "stream_index": 2}
    monkeypatch.setattr("whisper.queue.select_audio_track", Mock(return_value=track))
    monkeypatch.setattr("whisper.queue.get_audio_track_by_index", Mock(return_value=track))
    monkeypatch.setattr(
        "db.repositories.series_audio.SeriesAudioRepository.get_audio_track_pref",
        lambda self, series_id, instance_name: (
            2 if (series_id, instance_name) == (7, "second") else None
        ),
    )
    queue = WhisperQueue()
    monkeypatch.setattr("whisper.queue._queue", queue)
    manager = WhisperManager()
    backend = Mock(name="test")
    backend.supports_word_timestamps = True
    backend.transcribe.return_value = TranscriptionResult(
        srt_content=SRT, detected_language="ja", segment_count=2, backend_name="test"
    )
    manager.register_backend(type("TestBackend", (), {"name": "test"}))
    monkeypatch.setattr(manager, "get_backend", lambda name: backend if name == "test" else None)
    monkeypatch.setattr("whisper.get_whisper_manager", lambda: manager)
    record = Mock()
    monkeypatch.setattr("db.providers.record_subtitle_download", record)
    return video, backend, translator, record


def run(video):
    return core.translate_file(
        str(video),
        target_language="de",
        source_language="ja",
        arr_context={"sonarr_series_id": 7, "instance_name": "second"},
    )


def test_real_translation_path_uses_profile_and_pinned_track(pipeline):
    from whisper.queue import get_audio_track_by_index

    video, backend, translator, record = pipeline
    result = run(video)
    assert result["success"] and result.get("output_path"), result
    text = Path(result["output_path"]).read_text()
    assert "Guten Morgen." in text and "00:00:05,000" in text
    assert result["stats"]["source"] == "whisper"
    get_audio_track_by_index.assert_called_once_with(str(video), 2)
    assert translator.call_args.kwargs["source_lang"] == "ja"
    assert backend.transcribe.call_args.args[1] == "ja"
    assert not video.with_suffix(".ja.srt").exists()
    record.assert_not_called()


@pytest.mark.parametrize(
    "reason",
    [
        "disabled",
        "no_opt_in",
        "backend_changed",
        "cancel",
        "wrong",
        "empty",
        "broken_time",
        "target_only",
        "target_arrived",
        "unavailable",
    ],
)
def test_failed_auto_job_never_marks_a_download(pipeline, reason, monkeypatch):
    from db.config import save_config_entry

    video, backend, translator, record = pipeline
    output = video.with_suffix(".de.srt")
    response = backend.transcribe.return_value
    if reason == "disabled":
        save_config_entry("whisper_enabled", "false")
    if reason == "no_opt_in":
        save_config_entry("whisper_auto_fallback", "false")
    if reason == "backend_changed":
        monkeypatch.setattr(
            "whisper.queue.extract_audio_to_wav",
            lambda *a: save_config_entry("whisper_backend", "other"),
        )
    if reason == "cancel":
        from routes.whisper import _get_queue

        q = _get_queue()
        monkeypatch.setattr(
            "whisper.queue.extract_audio_to_wav",
            lambda *a: q.cancel_job(q.get_all_jobs()[0].job_id),
        )
    if reason == "wrong":
        response.detected_language = "en"
    if reason == "empty":
        response.srt_content = ""
    if reason == "broken_time":
        response.srt_content = SRT.replace("07,000", "04,000")
    if reason == "target_only":
        monkeypatch.setattr(core, "_only_target_audio", lambda *a, **k: True)
    if reason == "target_arrived":

        def save_concurrent(*a, **k):
            output.write_text("manual edit")
            return translator.return_value

        translator.side_effect = save_concurrent
    if reason == "unavailable":
        response.success = False
    result = run(video)
    if reason == "target_only":
        assert result["stats"]["skipped"]
    else:
        assert not result["success"], result
    if reason in {"disabled", "no_opt_in", "backend_changed", "cancel", "target_only"}:
        backend.transcribe.assert_not_called()
    if reason == "target_arrived":
        assert output.read_text() == "manual edit"
    else:
        assert not output.exists()
    record.assert_not_called()


@pytest.mark.parametrize("opt_in", [False, True])
def test_low_score_still_translates_when_speech_unavailable(pipeline, monkeypatch, opt_in):
    from db.config import save_config_entry

    video, backend, translator, record = pipeline
    save_config_entry("whisper_auto_fallback", str(opt_in).lower())
    backend.transcribe.return_value.success = False
    sub = video.parent / "provider.srt"
    sub.write_text(SRT)
    monkeypatch.setattr(
        core, "_search_providers_for_source_sub", lambda *a, **k: (str(sub), "srt", 20, "ja")
    )
    result = run(video)
    assert result["success"] and result["stats"]["source"] == "provider_source_srt"
    assert backend.transcribe.call_count == int(opt_in)


def test_script_change_allows_natural_expansion_but_rejects_long_model_responses():
    from translator.quality import validate_translation_output

    japanese = ["こんにちは", "元気ですか"]
    assert validate_translation_output(japanese, ["Guten Morgen.", "Wie geht es dir?"])[0]
    assert not validate_translation_output(japanese, ["An explanation " * 10, "A story " * 15])[0]
    assert not validate_translation_output(["Hello"], ["Much too long"])[0]


def test_local_word_alignment_with_approved_names_only(pipeline, monkeypatch):
    from translator.whisper_flow import _terms

    video, backend, translator, record = pipeline
    monkeypatch.setattr(
        "translator.manager._load_glossary_entries",
        lambda *a: [
            {"approved": 1, "source_term": "北山"},
            {"approved": 1, "source_term": "Never\ncopy"},
            {"approved": 0, "source_term": "Pending"},
        ],
    )
    assert _terms(7, "de") == "北山"
    backend.name = "faster_whisper"
    assert run(video)["success"]
    assert backend.transcribe.call_args.kwargs["initial_prompt"] == "北山"
    assert backend.transcribe.call_args.kwargs["word_timestamps"] is True


def test_untagged_explicit_manual_job_requires_confirmation(pipeline, monkeypatch):
    from routes.whisper import _get_queue
    from whisper import get_whisper_manager

    video, backend, translator, record = pipeline
    q = _get_queue()
    monkeypatch.setattr(
        "whisper.queue.get_audio_track_by_index",
        Mock(return_value={"language": "und", "stream_index": 2}),
    )
    monkeypatch.setattr("whisper.queue.threading.Thread", lambda **kw: Mock(start=kw["target"]))
    for confirmed in [False, True]:
        job = q.submit(
            str(confirmed),
            str(video),
            "ja",
            "ja",
            get_whisper_manager(),
            audio_track_index=2,
            confirm_language=confirmed,
        )
        assert q.get_job(job).status == ("completed" if confirmed else "failed")
    assert backend.transcribe.call_count == 1
    assert not list(video.parent.glob("*.srt"))
    record.assert_not_called()


def test_manual_consent_cannot_switch_backend(client, tmp_path, monkeypatch):
    from db.config import save_config_entry

    video = tmp_path / "test.mkv"
    video.touch()
    with client.application.app_context():
        save_config_entry("whisper_enabled", "true")
        save_config_entry("whisper_backend", "subgen")
    submit = Mock()
    monkeypatch.setattr("whisper.queue.WhisperQueue.submit", submit)
    response = client.post(
        "/api/v1/whisper/transcribe",
        json=dict(file_path=str(video), language="ja", backend="faster_whisper"),
    )
    assert response.status_code == 409
    submit.assert_not_called()


def test_provider_retry_does_not_replace_an_edit(pipeline, monkeypatch):
    video, backend, translator, _ = pipeline
    output = video.with_suffix(".de.srt")
    sub = video.parent / "provider.srt"
    sub.write_text(SRT)
    monkeypatch.setattr(
        core, "_search_providers_for_source_sub", lambda *a, **k: (str(sub), "srt", 20, "ja")
    )

    def edit(*a, **k):
        output.write_text("manual edit")
        return translator.return_value

    translator.side_effect = edit
    assert not run(video)["success"]
    assert translator.call_count == 1 and output.read_text() == "manual edit"


def test_replaced_video_invalidates_transcription(pipeline):
    video, backend, translator, _ = pipeline

    def changed(*a, **k):
        video.write_bytes(b"other cut")
        return backend.transcribe.return_value

    backend.transcribe.side_effect = changed
    assert not run(video)["success"]
    assert not video.with_suffix(".de.srt").exists()
    translator.assert_not_called()


def test_scheduler_stop_during_wav_extraction_prevents_transmission(pipeline, monkeypatch):
    from threading import Event

    from services.scheduler.cancellation import bound
    from translator.errors import TranslationAbortedError

    video, backend, translator, _ = pipeline
    stop = Event()
    monkeypatch.setattr("whisper.queue.extract_audio_to_wav", lambda *a: stop.set())
    with bound(stop), pytest.raises(TranslationAbortedError):
        run(video)
    backend.transcribe.assert_not_called()


@pytest.mark.parametrize("edited", [True, False])
def test_deferred_provider_source_respects_score_and_edits(pipeline, edited):
    from db.quality import mark_user_modified
    from db.repositories.providers import ProviderRepository

    video, backend, translator, _ = pipeline
    source = video.with_suffix(".ja.srt")
    source.write_text(SRT)
    ProviderRepository().record_subtitle_download(
        "TestProvider", "abc", "ja", "srt", str(video), 17
    )
    if edited:
        mark_user_modified(str(source))
    result = run(video)
    assert result["success"], result
    assert backend.transcribe.called is not edited


def test_restore_instead_of_losing_most_dialogue(pipeline):
    import pysubs2

    from services.retranslation_targets import RetranslationTargets
    from tests.test_translator_core import _make_srt_file

    video, *_ = pipeline
    output = video.with_suffix(".de.srt")
    doc = pysubs2.SSAFile()
    for i in range(300):
        doc.append(
            pysubs2.SSAEvent(start=i * 3000, end=i * 3000 + 2000, text="Here is another sentence.")
        )
    doc.save(str(output))
    original = output.read_bytes()
    targets = RetranslationTargets(str(video), "de")
    targets.stage()
    try:
        with targets.guard():
            result = run(video)
            assert not result["success"]
    finally:
        targets.finish(None)
    assert output.read_bytes() == original


@pytest.mark.parametrize("outcome", ["completed", "unavailable", "opted_out", "provisional"])
def test_scheduled_speech_from_search_to_final_file(pipeline, monkeypatch, outcome):
    from config import get_settings
    from db.config import save_config_entry
    from db.models.core import SubtitleAutomationQueueEntry as Entry
    from db.wanted import get_wanted_item, upsert_wanted_item
    from services.subtitle_automation_runner import SubtitleAutomationRunner
    from tests.test_search_translate_fallback_handoff import _no_provider_hits
    from wanted_search import process_wanted_item
    from whisper.queue import get_audio_track_by_index

    video, backend, translator, record = pipeline
    item_id, _ = upsert_wanted_item(
        item_type="episode",
        file_path=str(video),
        target_language="de",
        sonarr_series_id=7,
        instance_name="second",
        embedded_languages=[],
    )
    _no_provider_hits(monkeypatch)
    monkeypatch.setattr(get_settings(), "wanted_auto_translate", True)
    monkeypatch.setattr(
        "services.mt_provisional._resolve_profile_for_item",
        lambda item: {
            "source_language": "ja",
            "mt_keep_seeking_original": outcome == "provisional",
        },
    )
    result = process_wanted_item(item_id, allow_translate_fallback=False)
    assert result["status"] == "queued_for_translation", result
    backend.transcribe.assert_not_called()
    record.assert_not_called()
    assert get_wanted_item(item_id)["status"] == "wanted"
    if outcome == "unavailable":
        backend.transcribe.return_value.success = False
    if outcome == "opted_out":
        save_config_entry("whisper_auto_fallback", "false")

    runner = SubtitleAutomationRunner()
    assert runner.process_one(task_types={Entry.TASK_SIDECAR_TRANSLATE})
    assert not runner.process_one(task_types={Entry.TASK_SIDECAR_TRANSLATE})
    entry = Entry.query.filter_by(wanted_item_id=item_id).one()
    target = video.with_suffix(".de.srt")
    if outcome == "opted_out":
        backend.transcribe.assert_not_called()
    else:
        get_audio_track_by_index.assert_called_once_with(str(video), 2)
        assert backend.transcribe.call_args.args[1] == "ja"
    if outcome in {"unavailable", "opted_out"}:
        assert entry.state != "done"
        assert not target.exists()
        record.assert_not_called()
        assert get_wanted_item(item_id)["status"] == "wanted"
        return
    assert entry.state == "done", entry.last_error
    assert "Guten Morgen." in target.read_text()
    assert translator.call_args.kwargs["source_lang"] == "ja"
    record.assert_called_once()
    assert record.call_args.kwargs["source"] == "machine_translation"
    assert record.call_args.kwargs["file_path"] == str(video)
    if outcome == "provisional":
        assert get_wanted_item(item_id)["status"] == "provisional"
    else:
        assert get_wanted_item(item_id) is None


def test_unavailable_job_journal_does_not_dispatch_audio(app_ctx, pipeline, monkeypatch):
    from routes.whisper import _get_queue

    client = app_ctx.test_client()

    video, backend, *_ = pipeline
    monkeypatch.setattr("whisper.queue.create_whisper_job", Mock(side_effect=RuntimeError()))
    monkeypatch.setattr("whisper.queue.threading.Thread", lambda **kw: Mock(start=kw["target"]))
    response = client.post(
        "/api/v1/whisper/transcribe", json={"file_path": str(video), "language": "ja"}
    )
    assert response.status_code == 503
    assert not run(video)["success"]
    assert not _get_queue().get_all_jobs()
    backend.transcribe.assert_not_called()


def test_manual_result_persistence_failure_is_visible(pipeline, monkeypatch):
    from db.whisper import get_whisper_job, update_whisper_job
    from routes.whisper import _get_queue
    from whisper import get_whisper_manager

    video, *_ = pipeline

    def reject_output(job_id, **kwargs):
        if "srt_content" in kwargs:
            raise OSError("read-only storage")
        return update_whisper_job(job_id, **kwargs)

    monkeypatch.setattr("whisper.queue.update_whisper_job", reject_output)
    monkeypatch.setattr("whisper.queue.threading.Thread", lambda **kw: Mock(start=kw["target"]))
    queue = _get_queue()
    job = queue.submit("manual", str(video), "ja", "ja", get_whisper_manager())
    assert get_whisper_job(job)["status"] == "failed"
    assert queue.get_job(job).status == "failed"


@pytest.mark.parametrize("data", [["path"], {"file_path": [1]}, {"file_path": "bad\x00path"}])
def test_invalid_manual_payload(client, data):
    assert client.post("/api/v1/whisper/transcribe", json=data).status_code == 400


def test_pending_speech_saves_provider_quota_and_respects_paused_search(pipeline, monkeypatch):
    from config import get_settings
    from db.wanted import get_wanted_item, upsert_wanted_item
    from services.subtitle_automation_runner import SubtitleAutomationRunner
    from services.wanted_search_filters import available_queue_items
    from tests.test_search_translate_fallback_handoff import _no_provider_hits
    from wanted_search import process_wanted_item

    video, backend, *_ = pipeline
    item_id, _ = upsert_wanted_item("episode", str(video), target_language="de")
    _no_provider_hits(monkeypatch)
    settings = get_settings()
    for key in [
        "wanted_auto_translate",
        "subtitle_automation_enabled",
        "subtitle_automation_queue_enabled",
    ]:
        monkeypatch.setattr(settings, key, True)
    monkeypatch.setattr(
        "services.mt_provisional._resolve_profile_for_item", lambda item: {"source_language": "ja"}
    )
    result = process_wanted_item(item_id, allow_translate_fallback=False)
    assert result["status"] == "queued_for_translation", result
    row = get_wanted_item(item_id)
    other = {**row, "file_path": "different/video.mkv"}
    assert available_queue_items([], [row, other]) == ([], [other])
    assert (
        process_wanted_item(item_id, allow_translate_fallback=False)["status"]
        == "queued_for_translation"
    )
    assert get_wanted_item(item_id)["search_count"] == row["search_count"]
    settings.wanted_auto_translate = False
    assert available_queue_items([], [row]) == ([], [row])
    runner = SubtitleAutomationRunner()
    assert runner.drain(max_items=1) == 0
    backend.transcribe.assert_not_called()
    settings.wanted_auto_translate = True
    assert runner.drain(max_items=1) == 1
    assert video.with_suffix(".de.srt").exists()


@pytest.mark.parametrize("event", ["edit", "cancel", "different_video"])
def test_direct_search_must_stop_after_guarded_translation_conflict(pipeline, monkeypatch, event):
    from types import SimpleNamespace

    from db.wanted import upsert_wanted_item
    from tests.test_search_translate_fallback_handoff import _no_provider_hits
    from wanted_search import process, process_wanted_item

    video, _, translator, _ = pipeline
    item_id, _ = upsert_wanted_item("episode", str(video), target_language="de")
    manager = _no_provider_hits(monkeypatch)
    manager.search_and_download_best.return_value = SimpleNamespace(
        provider_name="site",
        subtitle_id="001",
        score=12,
        score_breakdown={},
        content=b"source",
        format=SimpleNamespace(value="ass"),
    )
    source = video.with_suffix(".ja.ass")
    source.touch()
    manager.save_subtitle.return_value = str(source)
    target = video.with_suffix(".de.srt")
    monkeypatch.setattr(process, "_try_target_ass_direct", lambda ctx: None)
    monkeypatch.setattr(
        "services.mt_provisional._resolve_profile_for_item", lambda item: {"source_language": "ja"}
    )
    monkeypatch.setattr("services.foreign_tracks.sidecars.provider_source_score", lambda *a: 12)
    monkeypatch.setattr(process, "skip_srt_reason", lambda *a: None)
    next_step = Mock(return_value={"status": "unsafe"})
    monkeypatch.setattr(process, "_try_target_srt_direct", next_step)

    def intervene(*a, **k):
        if event == "edit":
            target.write_text("manual edit")
        elif event == "different_video":
            video.write_bytes(b"other cut")
        return translator.return_value

    if event == "cancel":
        from routes.whisper import _get_queue

        q = _get_queue()
        monkeypatch.setattr(
            "whisper.queue.extract_audio_to_wav",
            lambda *a: q.cancel_job(q.get_all_jobs()[0].job_id),
        )
    translator.side_effect = intervene
    result = process_wanted_item(item_id, auto_translate=True)
    next_step.assert_not_called()
    assert result["status"] in {"skipped", "stopped"}, result
    if event == "edit":
        assert target.read_text() == "manual edit"
    else:
        assert not target.exists()


@pytest.mark.parametrize("edited", [False, True])
def test_previously_rejected_signs_can_be_repaired_only_with_verified_backup(
    pipeline, monkeypatch, edited
):
    from services.subtitle_versions import latest_backup

    video, backend, translator, _ = pipeline
    target = video.with_suffix(".de.srt")
    original = "1\n00:00:01,000 --> 00:00:03,000\nOpening\n"
    target.write_text(original)
    monkeypatch.setattr("services.suspect_sidecars._discounted", lambda *a: True)

    def model(*a, **kw):
        if edited:
            target.write_text("manual edit")
        return translator.return_value

    translator.side_effect = model
    result = run(video)
    assert backend.transcribe.called
    if edited:
        assert not result["success"]
        assert target.read_text() == "manual edit"
    else:
        assert result["success"], result
        assert "Guten Morgen." in target.read_text()
        assert Path(latest_backup(str(target))).read_text() == original


@pytest.mark.parametrize("reason", ["missing_backup", "bad_backup", "editor"])
def test_preserve_rejected_subtitle_when_repair_is_unsafe(pipeline, monkeypatch, reason):
    from db.quality import mark_user_modified

    video, backend, *_ = pipeline
    target = video.with_suffix(".de.srt")
    original = "1\n00:00:01,000 --> 00:00:03,000\nOpening\n"
    target.write_text(original)
    monkeypatch.setattr("services.suspect_sidecars._discounted", lambda *a: True)
    if reason == "editor":
        mark_user_modified(str(target))
    else:
        saved = video.with_suffix(".de.srt.bak")
        saved.write_text("stale backup")
        monkeypatch.setattr(
            "services.subtitle_versions.backup_before_change",
            lambda *a: str(saved) if reason == "bad_backup" else None,
        )
    assert not run(video)["success"]
    assert target.read_text() == original
    if reason == "editor":
        backend.transcribe.assert_not_called()


@pytest.mark.parametrize("deferred", [True, False])
def test_converted_source_uses_actual_saved_extension_for_score(pipeline, monkeypatch, deferred):
    from types import SimpleNamespace

    from config import get_settings
    from db.wanted import upsert_wanted_item
    from services.subtitle_automation_runner import SubtitleAutomationRunner
    from tests.test_search_translate_fallback_handoff import _no_provider_hits
    from wanted_search import process, process_wanted_item

    video, backend, *_ = pipeline
    item_id, _ = upsert_wanted_item("episode", str(video), target_language="de")
    manager = _no_provider_hits(monkeypatch)
    manager.search_and_download_best.return_value = SimpleNamespace(
        provider_name="site",
        subtitle_id="001",
        score=12,
        score_breakdown={},
        content=b"source",
        format=SimpleNamespace(value="unknown"),
    )
    source = video.with_suffix(".ja.srt")
    source.write_text(SRT)
    manager.save_subtitle.return_value = str(source)
    monkeypatch.setattr(get_settings(), "wanted_auto_translate", True)
    monkeypatch.setattr(process, "_try_target_ass_direct", lambda ctx: None)
    monkeypatch.setattr(
        "services.mt_provisional._resolve_profile_for_item", lambda item: {"source_language": "ja"}
    )
    result = process_wanted_item(item_id, defer_translation=deferred)
    if deferred:
        assert result["status"] == "queued_for_translation", result
        assert SubtitleAutomationRunner().process_one()
    else:
        assert result["status"] == "found", result
    backend.transcribe.assert_called_once()
    assert video.with_suffix(".de.srt").exists()


def test_unresolved_silence_never_becomes_an_automatic_download(pipeline):
    video, backend, translator, record = pipeline
    backend.transcribe.return_value.srt_content = SRT.replace("07,000", "59,000")
    result = run(video)
    assert not result["success"]
    translator.assert_not_called()
    record.assert_not_called()
    assert not video.with_suffix(".de.srt").exists()


def test_only_automatic_speech_gets_more_time_for_longer_translation(pipeline):
    import pysubs2

    video, backend, translator, _ = pipeline
    backend.transcribe.return_value.srt_content = SRT.replace("03,000", "01,400")
    result = run(video)
    assert result["success"], result
    cues = pysubs2.load(result["output_path"])
    assert cues[0].start == 1000 and 1650 <= cues[0].end <= 2500
    assert (cues[1].start, cues[1].end) == (5000, 7000)


@pytest.mark.parametrize("answer", [["はい", "いいえ", "朝", "夜"], ["Ja", "Nein", "Tag", ""]])
def test_whisper_never_publishes_an_echo_or_drops_a_spoken_line(pipeline, answer):
    video, backend, translator, _ = pipeline
    backend.transcribe.return_value.segment_count = 4
    backend.transcribe.return_value.srt_content = "\n".join(
        f"{i}\n00:00:0{i},000 --> 00:00:0{i},900\n{text}\n"
        for i, text in enumerate(["はい", "いいえ", "朝", "夜"], 1)
    )
    translator.return_value = (answer, _make_result(answer))
    result = run(video)
    assert not result["success"]
    assert not video.with_suffix(".de.srt").exists()


def test_speech_translation_uses_the_same_hold_limit_including_last_cue(pipeline):
    import pysubs2

    video, backend, translator, _ = pipeline
    response = backend.transcribe.return_value
    response.duration_seconds = 7.0
    response.srt_content = (
        SRT.replace("03,000", "01,800")
        .replace("07,000", "05,800")
        .replace("こんにちは", "今日は晴れています")
        .replace("元気ですか", "今日も晴れています")
    )
    response.reading_limits = (2300, 6300)
    answers = ["Heute scheint die Sonne wieder.", "Heute scheint die Sonne wieder."]
    translator.return_value = (answers, _make_result(answers))
    result = run(video)
    assert result["success"], result
    assert [c.end for c in pysubs2.load(result["output_path"])] == [2300, 6300]


def test_auto_subgen_cannot_claim_a_longer_clip(pipeline, monkeypatch):
    import wave

    video, backend, translator, _ = pipeline

    def extract(_video, _track, path):
        with wave.open(path, "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", ""))
            file.writeframes(bytes(32000))

    monkeypatch.setattr("whisper.queue.extract_audio_to_wav", extract)
    backend.name = "subgen"
    backend.transcribe.return_value.backend_name = "subgen"
    backend.transcribe.return_value.duration_seconds = 7
    assert not run(video)["success"]
    translator.assert_not_called()


@pytest.mark.parametrize(
    "tracks, spoken",
    [
        # Anime: the profile asks for English subtitles, only Japanese is spoken.
        ([("jpn", {})], "ja"),
        # A dub in the profile's language wins over the original.
        ([("jpn", {"default": 1}), ("eng", {})], "en"),
        # Never transcribe a commentary, a dub in the target language or an untagged track.
        ([("ger", {"default": 1}), ("eng", {"comment": 1}), ("und", {}), ("jpn", {})], "ja"),
    ],
)
def test_spoken_language_comes_from_the_dialogue_track(pipeline, monkeypatch, tracks, spoken):
    video, backend, translator, record = pipeline
    streams = [
        {"stream_index": i, "language": lang, "title": "", "disposition": flags}
        for i, (lang, flags) in enumerate(tracks)
    ]
    monkeypatch.setattr("whisper.audio.get_audio_streams", lambda _: streams)
    monkeypatch.setattr("whisper.queue.select_audio_track", audio.select_audio_track)
    backend.transcribe.return_value.detected_language = spoken
    result = core.translate_file(str(video), target_language="de", source_language="en")
    assert result["success"], result
    assert backend.transcribe.call_args.args[1] == spoken
    assert translator.call_args.kwargs["source_lang"] == spoken


def test_manual_transcript_gets_the_same_cue_handling(pipeline, monkeypatch):
    from routes.whisper import _get_queue
    from whisper import get_whisper_manager

    video, backend, translator, record = pipeline
    backend.name = "faster_whisper"
    q = _get_queue()
    monkeypatch.setattr("whisper.queue.threading.Thread", lambda **kw: Mock(start=kw["target"]))
    job = q.submit("manual", str(video), "ja", "ja", get_whisper_manager())
    assert q.get_job(job).status == "completed"
    assert backend.transcribe.call_args.kwargs["word_timestamps"] is True
    assert backend.transcribe.call_args.kwargs["subtitle_draft"] is True


def test_only_the_source_language_is_heard_when_any_source_is_off(pipeline, monkeypatch):
    from config import get_settings

    video, backend, translator, record = pipeline
    monkeypatch.setattr(get_settings(), "auto_translate_any_source", False)
    track = {"stream_index": 0, "language": "jpn", "title": "", "disposition": {}}
    monkeypatch.setattr("whisper.audio.get_audio_streams", lambda _: [track])
    monkeypatch.setattr("whisper.queue.select_audio_track", audio.select_audio_track)
    result = core.translate_file(str(video), target_language="de", source_language="en")
    assert not result["success"]
    backend.transcribe.assert_not_called()


def test_a_model_without_the_language_is_not_a_broken_backend(pipeline):
    from whisper import get_whisper_manager

    video, backend, translator, record = pipeline
    backend.transcribe.return_value = TranscriptionResult(
        success=False, error="This Whisper model supports English only.", request_rejected=True
    )
    manager = get_whisper_manager()
    for _ in range(8):
        manager.transcribe("speech.wav", "ja")
    assert backend.transcribe.call_count == 8
