"""The drain stops its own translation before the scheduler's timeout does.

One sidecar translation can outlast the whole job timeout (prod 2026-12-28,
#149: three ticks in a row were recorded ``timeout`` while each requeued its
item as intended). The tick has to end on its own and leave the run ``ok``.
"""

import time
from unittest.mock import MagicMock, patch

from services import subtitle_automation_runner as runner_module
from services.scheduler import cancellation
from translator.errors import TranslationAbortedError


def _claim():
    return {
        "id": 1,
        "wanted_item_id": 2,
        "file_path": "/media/show.mkv",
        "target_language": "de",
        "task_type": "sidecar_translate",
    }


def test_tick_stops_a_long_translation_itself_and_requeues_it():
    repo = MagicMock()
    repo.claim_next.side_effect = [_claim(), None]

    def long_translation(*_args):
        limit = time.monotonic() + 3
        while time.monotonic() < limit:
            if cancellation.abort_requested():
                raise TranslationAbortedError("asked to stop")
            time.sleep(0.01)

    settings = MagicMock(wanted_auto_translate=True)
    event = cancellation.begin_run("subtitle_automation")
    try:
        with (
            cancellation.bound(event),
            patch.object(runner_module, "JOB_TIMEOUT_S", 1, create=True),
            patch.object(runner_module, "WIND_DOWN_S", 0.8, create=True),
            patch.object(runner_module, "SubtitleAutomationQueueRepository", return_value=repo),
            patch.object(runner_module, "_eligible_task_types", return_value={"sidecar_translate"}),
            patch.object(runner_module, "_auto_sync_enabled", return_value=True),
            patch.object(runner_module, "_standalone_task_refusal", return_value=None),
            patch.object(runner_module, "get_settings", return_value=settings),
            patch.object(
                runner_module.SubtitleAutomationRunner, "_translate_sidecar", long_translation
            ),
        ):
            runner_module.subtitle_automation_tick()
    finally:
        cancellation.end_run("subtitle_automation", event)

    repo.release_for_retry.assert_called_once()
    repo.mark_done.assert_not_called()
    repo.mark_failed.assert_not_called()


def test_job_timeout_is_the_one_the_drain_plans_around():
    from services.scheduler import _build_default_jobs

    spec = next(s for s in _build_default_jobs() if s.id == "subtitle_automation")

    assert spec.timeout_s == runner_module.JOB_TIMEOUT_S
    assert 0 < runner_module.WIND_DOWN_S < spec.timeout_s
