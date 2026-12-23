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


@pytest.mark.parametrize("tag", ["und", "", None])
def test_untagged_audio_needs_specific_series_language(tag, monkeypatch):
    context = {"sonarr_series_id": 17}
    probe = {"streams": [{"codec_type": "audio", "tags": {"language": tag}}]}
    monkeypatch.setattr("db.profiles.get_series_profile_assignments", lambda instance: {17: 2})
    monkeypatch.setattr(
        "db.profiles.get_series_profile", lambda key, instance: {"source_language": "de"}
    )
    assert _only_target_audio(probe, "de", "file.mkv", context)
    assert not _only_target_audio(probe, "de", "file.mkv", dict(context, original_language="en"))
    assert not _only_target_audio(probe, "de", "file.mkv", {"sonarr_series_id": 1})
    probe["streams"].append({"codec_type": "audio", "tags": {"language": "eng"}})
    assert not _only_target_audio(probe, "de", "file.mkv", context)


def test_translation_recovery_preserves_live_and_interrupted_jobs(monkeypatch):
    from unittest.mock import Mock, call

    from services import translation_recovery as recovery

    queue = Mock()
    queue.get_backend_info.return_value = {"type": "rq"}
    queue.get_job.side_effect = lambda key: True if key == "live" else None
    update = Mock()
    monkeypatch.setattr(recovery, "update_job", update)
    monkeypatch.setattr(
        recovery,
        "get_jobs",
        lambda status, per_page: {
            "data": [{"id": "live"}, {"id": "running"}]
            if status == "running"
            else [{"id": "force", "force": True}, {"id": "waiting"}]
        },
    )
    # Redis unreachable: the queue cannot tell whose jobs these are, claim none.
    queue.redis_client.ping.side_effect = ConnectionError("down")
    with pytest.raises(ConnectionError):  # app.py logs it; nothing is claimed
        recovery.recover(queue, True)
    update.assert_not_called()
    queue.redis_client.ping.side_effect = None
    queue.contains_job.side_effect = [False, ConnectionError("lost connection")]
    with pytest.raises(ConnectionError):
        recovery.recover(queue, True)
    update.assert_not_called()
    queue.contains_job.side_effect = lambda key: key == "live"
    # #124: a 'running' row with no Redis job was run inline by the web
    # process that just restarted; the Redis worker's job stays untouched and
    # queued rows stay with Redis.
    recovery.recover(queue, True)
    assert update.call_args_list == [call("running", "failed", error=recovery.INTERRUPTED)]
    queue.enqueue.assert_not_called()
    update.reset_mock()
    queue.get_backend_info.return_value = {"type": "memory"}
    recovery.recover(queue, True)
    assert update.call_args_list == [
        call(k, "failed", error=recovery.INTERRUPTED) for k in ("running", "force")
    ]
    assert queue.enqueue.call_count == 1 and queue.enqueue.call_args.kwargs["job_id"] == "waiting"


def test_series_language_survives_queue_context():
    from unittest.mock import patch

    from routes.translate._helpers import _build_arr_context

    with patch("config.get_settings"):
        context = _build_arr_context(
            dict(
                sonarr_series_id=21,
                sonarr_episode_id=19,
                originalLanguage={"iso6391": "de"},
                instance_name="test",
            )
        )
    assert context["instance_name"] == "test"
    assert _only_target_audio({"streams": [{"codec_type": "audio"}]}, "de", "file.mkv", context)


def test_wanted_supplies_instance_and_language():
    from wanted_search.process import _build_arr_context

    item = dict(sonarr_series_id=4, instance_name="second", original_language="de")
    assert _build_arr_context(item) == item


def test_url_credentials_redacted_from_health_and_translation_errors():
    from unittest.mock import patch

    from translation.libretranslate import LibreTranslateBackend

    url = "http://user123:pw%40example@localhost:5000"
    backend = LibreTranslateBackend(url=url)
    error = RuntimeError(f"{url}/languages user123 pw@example")
    with patch("translation.libretranslate.get_with_checked_redirects", side_effect=error):
        ok, message = backend.health_check()
    assert not ok
    assert "user123" not in message and "pw@" not in message and "pw%40" not in message
