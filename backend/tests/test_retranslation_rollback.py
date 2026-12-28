"""Re-translation keeps the previous subtitle until a replacement is verified."""

from concurrent.futures import Future
from unittest.mock import patch

import pytest

from config import reload_settings
from db.config import save_config_entry
from db.wanted import get_wanted_item, upsert_wanted_item
from services import retranslation


@pytest.fixture
def episode(client, tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", str(tmp_path))
    reload_settings()
    video = tmp_path / "ep.mkv"
    video.write_bytes(b"video")
    with client.application.app_context():
        save_config_entry("translation_enabled", "true")
        item_id, _ = upsert_wanted_item(
            item_type="episode", file_path=str(video), target_language="de"
        )
    for name in ("ep.de.ass", "ep.ger.srt", "ep.de.ass.quality.json", "ep.en.srt"):
        (tmp_path / name).write_bytes(name.encode())
    monkeypatch.setattr("routes.translate.retranslate.submit_background", lambda fn: fn())
    yield item_id, video
    monkeypatch.undo()
    reload_settings()


def _intact(video):
    for name in ("ep.de.ass", "ep.ger.srt", "ep.de.ass.quality.json", "ep.en.srt"):
        assert (video.parent / name).read_bytes() == name.encode()
    assert not list(video.parent.glob(".sublarr_trash/*/manifest.json"))


@pytest.mark.parametrize(
    "result",
    [
        None,  # job removed between scheduling and execution
        {"success": False, "error": "Whisper failed"},
        {"success": True, "status": "whisper_pending"},
        {"success": True, "stats": {"skipped": True}},
        {"success": True, "output_path": "ep.de.srt"},  # reported, but absent
        {"success": True, "output_path": "ep.en.srt"},  # wrong language
    ],
)
def test_single_restores_when_no_replacement(client, episode, result):
    item_id, video = episode
    if result and result.get("output_path"):
        result = {**result, "output_path": str(video.parent / result["output_path"])}
    with patch("routes.translate.retranslate._run_job", return_value=result):
        response = client.post(f"/api/v1/retranslate/{item_id}")
    assert response.status_code == 202
    _intact(video)
    with client.application.app_context():
        assert get_wanted_item(item_id)["status"] == "wanted"


def test_failed_job_does_not_replace_an_intervening_edit(client, episode):
    item_id, video = episode
    target = video.with_suffix(".de.ass")

    def concurrent_edit(_job):
        target.write_bytes(b"manual edit")
        return {"success": False}

    with patch("routes.translate.retranslate._run_job", side_effect=concurrent_edit):
        response = client.post(f"/api/v1/retranslate/{item_id}")
    assert response.status_code == 202
    assert target.read_bytes() == b"manual edit"
    assert video.with_suffix(".ger.srt").read_bytes() == b"ep.ger.srt"
    (backup,) = video.parent.glob(".sublarr_trash/*/ep.de.ass")
    assert backup.read_bytes() == b"ep.de.ass"
    assert backup.with_suffix(".ass.quality.json").exists()


@pytest.mark.parametrize("failure", ["create", "missing", "submit", "cancel"])
def test_enqueue_failure_restores_targets(client, episode, monkeypatch, failure):
    item_id, video = episode

    def broken(*args, **kwargs):
        raise RuntimeError("queue unavailable")

    if failure == "create":
        monkeypatch.setattr("db.jobs.create_job", broken)
    elif failure == "missing":
        monkeypatch.setattr("db.jobs.create_job", lambda *a, **k: None)
    elif failure == "submit":
        monkeypatch.setattr("routes.translate.retranslate.submit_background", broken)
    else:
        future = Future()
        monkeypatch.setattr("routes.translate.retranslate.submit_background", lambda fn: future)
    response = client.post(f"/api/v1/retranslate/{item_id}")
    if failure == "cancel":
        assert response.status_code == 202
        assert future.cancel()
    else:
        assert response.status_code == 503
    _intact(video)


def test_partial_move_is_rolled_back(client, episode, monkeypatch):
    from services.trash_actions import TrashBatch

    item_id, video = episode
    move = TrashBatch.move
    monkeypatch.setattr(
        TrashBatch, "move", lambda self, path: "full" if self.entries else move(self, path)
    )
    with patch("db.jobs.create_job") as create:
        response = client.post(f"/api/v1/retranslate/{item_id}")
    assert response.status_code == 409
    create.assert_not_called()
    _intact(video)


def test_batch_does_not_refresh_outdated_job_without_a_new_target(client, episode):
    _, video = episode
    jobs = [{"file_path": str(video), "id": str(i)} for i in range(3)]
    with (
        patch("db.jobs.get_outdated_jobs", return_value=jobs),
        patch("db.jobs.update_job") as update,
        patch("services.mt_provisional.record_mt_output") as record,
        patch(
            "translator.translate_file",
            side_effect=[
                RuntimeError("Whisper failed"),
                {"success": True, "stats": {"skipped": True}},
                {"success": True, "output_path": str(video.with_suffix(".de.ass"))},
            ],
        ),
        patch("routes.translate.retranslate.emit_event") as event,
    ):
        response = client.post("/api/v1/retranslate/batch")
    assert response.status_code == 202
    _intact(video)
    update.assert_not_called()
    record.assert_not_called()
    event.assert_called_once_with("translation_complete", {"count": 3, "succeeded": 0, "failed": 3})


def test_wanted_service_restores_when_the_job_disappears(client, episode):
    item_id, video = episode
    with (
        client.application.app_context(),
        patch("threading.Thread") as thread,
        patch("db.jobs.get_job", return_value=None),
    ):
        thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
        assert retranslation.retranslate_item(item_id)
        assert get_wanted_item(item_id)["status"] == "wanted"
    _intact(video)


def test_an_edit_while_waiting_does_not_get_translated_over(client, episode):
    item_id, video = episode
    waiting = []
    with (
        patch("routes.translate.retranslate.submit_background", side_effect=waiting.append),
        patch("routes.translate.retranslate._run_job") as run,
    ):
        response = client.post(f"/api/v1/retranslate/{item_id}")
        assert response.status_code == 202
        video.with_suffix(".de.ass").write_text("edited while waiting")
        waiting.pop()()
    run.assert_not_called()
    assert video.with_suffix(".de.ass").read_text() == "edited while waiting"
    assert video.with_suffix(".ger.srt").read_text() == "ep.ger.srt"


def test_empty_output_in_different_format_leaves_the_previous_sidecar(client, episode):
    item_id, video = episode

    def empty(_job):
        path = video.with_suffix(".de.srt")
        path.touch()
        return {"success": True, "output_path": str(path)}

    with patch("routes.translate.retranslate._run_job", side_effect=empty):
        response = client.post(f"/api/v1/retranslate/{item_id}")
    assert response.status_code == 202
    _intact(video)
    with client.application.app_context():
        from db.jobs import get_job

        assert get_job(response.json["job_id"])["status"] == "failed"
        assert get_wanted_item(item_id)["status"] == "wanted"


def test_symlink_trash_root_is_refused_before_any_move(client, episode):
    item_id, video = episode
    other = video.parent / "other"
    other.mkdir()
    (video.parent / ".sublarr_trash").symlink_to(other, target_is_directory=True)
    response = client.post(f"/api/v1/retranslate/{item_id}")
    assert response.status_code == 409
    assert not list(other.iterdir())
    _intact(video)
