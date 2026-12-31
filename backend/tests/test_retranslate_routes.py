"""Tests for POST /api/v1/retranslate/<id> — job-id vs wanted-item resolution.

Regression coverage for a prod bug: calling /retranslate/<wanted_item_id>
translated the file successfully but never touched the wanted_items row, so
the item sat in "wanted" forever even though its target subtitle already
existed on disk. The fix reuses services.retranslation._finalize_retranslation
(the same helper /wanted/batch-translate already relies on) so both entry
points flag MT output and resolve the wanted item identically.
"""

from unittest.mock import patch

import pytest

from db.config import save_config_entry
from db.wanted import get_wanted_item, upsert_wanted_item

# `client` fixture comes from conftest.py (temp_db-backed, SUBLARR_MEDIA_PATH
# already pointed at the system temp dir, which pytest's tmp_path nests under).


def _run_sync(monkeypatch):
    """Make submit_background execute inline instead of on the thread pool."""
    monkeypatch.setattr(
        "routes.translate.retranslate.submit_background",
        lambda fn, *a, **k: fn(*a, **k),
    )


def _translation(output_path, **stats):
    """A successful translation must actually install its reported output."""
    from pathlib import Path

    def write(*args, **kwargs):
        Path(output_path).write_text("new translation")
        return {"success": True, "output_path": str(output_path), "stats": stats}

    return write


class TestRetranslateSingleWithJobId:
    def test_job_id_path_does_not_touch_wanted_items(self, client, tmp_path, monkeypatch):
        """Re-translating a plain job (no associated wanted item) must not
        call the finalize helper at all — there's nothing to resolve."""
        _run_sync(monkeypatch)

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")

        media = tmp_path / "ep.mkv"
        media.write_text("x")
        fake_job = {"id": "j1", "status": "completed", "file_path": str(media)}

        with (
            patch("db.jobs.get_job", return_value=fake_job),
            patch(
                "routes.translate.retranslate._run_job",
                side_effect=_translation(tmp_path / "ep.de.ass"),
            ),
            patch("services.retranslation._finalize_retranslation") as mock_finalize,
        ):
            resp = client.post("/api/v1/retranslate/1")

        assert resp.status_code == 202
        mock_finalize.assert_not_called()


class TestRetranslateSingleWithWantedItem:
    def test_success_resolves_wanted_item_to_provisional(self, client, tmp_path, monkeypatch):
        """A genuine (non-skip) successful re-translation must flag the MT
        output and flip the wanted item to provisional — mirroring exactly
        what /wanted/batch-translate already does."""
        _run_sync(monkeypatch)

        from services import mt_provisional

        monkeypatch.setattr(mt_provisional, "_keep_seeking_or_none", lambda item: True)

        media = tmp_path / "ep.mkv"
        media.write_text("x")

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
            item_id, _ = upsert_wanted_item(
                item_type="episode", file_path=str(media), target_language="de"
            )

        out_path = str(tmp_path / "ep.de.ass")
        with (
            patch("db.jobs.get_job", return_value=None),
            patch(
                "routes.translate.retranslate._run_job",
                side_effect=_translation(out_path, format="ass", source="embedded_ass"),
            ),
        ):
            resp = client.post(f"/api/v1/retranslate/{item_id}")

        assert resp.status_code == 202
        with client.application.app_context():
            assert get_wanted_item(item_id)["status"] == "provisional"

    def test_skip_result_leaves_wanted_item_untouched(self, client, tmp_path, monkeypatch):
        """A skip (target already exists) must not flip the item to
        provisional and must not record an MT row — same contract as
        _finalize_retranslation's existing unit tests."""
        _run_sync(monkeypatch)

        media = tmp_path / "ep.mkv"
        media.write_text("x")

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
            item_id, _ = upsert_wanted_item(
                item_type="episode", file_path=str(media), target_language="de"
            )

        with (
            patch("db.jobs.get_job", return_value=None),
            patch(
                "routes.translate.retranslate._run_job",
                return_value={
                    "success": True,
                    "output_path": str(tmp_path / "ep.de.ass"),
                    "stats": {"skipped": True, "reason": "already exists"},
                },
            ),
        ):
            resp = client.post(f"/api/v1/retranslate/{item_id}")

        assert resp.status_code == 202
        with client.application.app_context():
            assert get_wanted_item(item_id)["status"] == "wanted"

    def test_failed_result_leaves_wanted_item_untouched(self, client, tmp_path, monkeypatch):
        _run_sync(monkeypatch)

        media = tmp_path / "ep.mkv"
        media.write_text("x")

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
            item_id, _ = upsert_wanted_item(
                item_type="episode", file_path=str(media), target_language="de"
            )

        with (
            patch("db.jobs.get_job", return_value=None),
            patch(
                "routes.translate.retranslate._run_job",
                return_value={"success": False, "error": "boom"},
            ),
        ):
            resp = client.post(f"/api/v1/retranslate/{item_id}")

        assert resp.status_code == 202
        with client.application.app_context():
            assert get_wanted_item(item_id)["status"] == "wanted"

    def test_unknown_id_returns_404(self, client):
        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
        with patch("db.jobs.get_job", return_value=None):
            resp = client.post("/api/v1/retranslate/999999")
        assert resp.status_code == 404


class TestRetranslateBatch:
    """Regression: /retranslate/batch called translate_file() directly and
    skipped services.mt_provisional.record_mt_output entirely -- unlike
    /retranslate/<id> and the wanted_search translate paths, a successful
    batch re-translation produced no History entry and no MT-flagged
    subtitle_downloads row (bug found 2026-07-08, same class as the single-
    retranslate gap this file's other tests cover)."""

    def test_success_records_mt_row_and_history_entry(self, client, tmp_path, monkeypatch):
        _run_sync(monkeypatch)

        media = tmp_path / "ep.mkv"
        media.write_text("x")
        out_path = str(tmp_path / "ep.de.ass")

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")

        with (
            patch(
                "db.jobs.get_outdated_jobs",
                return_value=[{"file_path": str(media)}],
            ),
            # The flow, not translate_file: translate_file itself writes the
            # History row (translator/action_record.py).
            patch(
                "translator.core._translate_file",
                side_effect=_translation(out_path, format="ass", translated=10),
            ),
        ):
            resp = client.post("/api/v1/retranslate/batch")

        assert resp.status_code == 202
        with client.application.app_context():
            from db.models.activity import EVENT_TRANSLATE, ActivityLog
            from db.models.providers import SubtitleDownload
            from extensions import db

            row = db.session.query(SubtitleDownload).filter_by(source="machine_translation").one()
            # file_path must be the VIDEO path -- see test_mt_provisional_record.py.
            assert row.file_path == str(media)

            activity_row = (
                db.session.query(ActivityLog)
                .filter_by(event_type=EVENT_TRANSLATE, file_path=out_path)
                .one()
            )
            assert activity_row.action == "retranslated"

    def test_skip_result_records_no_mt_row(self, client, tmp_path, monkeypatch):
        _run_sync(monkeypatch)

        media = tmp_path / "ep.mkv"
        media.write_text("x")

        with client.application.app_context():
            save_config_entry("translation_enabled", "true")

        with (
            patch(
                "db.jobs.get_outdated_jobs",
                return_value=[{"file_path": str(media)}],
            ),
            patch(
                "translator.translate_file",
                return_value={
                    "success": True,
                    "output_path": str(tmp_path / "ep.de.ass"),
                    "stats": {"skipped": True, "reason": "already exists"},
                },
            ),
        ):
            resp = client.post("/api/v1/retranslate/batch")

        assert resp.status_code == 202
        with client.application.app_context():
            from db.models.providers import SubtitleDownload
            from extensions import db

            count = (
                db.session.query(SubtitleDownload).filter_by(source="machine_translation").count()
            )
            assert count == 0

    def test_success_clears_outdated_flag(self, client, tmp_path, monkeypatch):
        """Regression: batch re-translation must refresh each job's config_hash
        to the current one, otherwise get_outdated_jobs keeps returning the same
        jobs forever and outdated_count never decrements (bug found 2026-07-08).
        Unlike the mocked-get_outdated_jobs tests above, this exercises the real
        job row through the real get_outdated_jobs query end-to-end."""
        _run_sync(monkeypatch)

        media = tmp_path / "ep.mkv"
        media.write_text("x")
        out_path = str(tmp_path / "ep.de.ass")

        with client.application.app_context():
            from config import get_settings
            from db.jobs import create_job, get_outdated_jobs_count, update_job

            save_config_entry("translation_enabled", "true")
            current_hash = get_settings().get_translation_config_hash()

            # A completed job translated under an older config -> outdated.
            job = create_job(str(media))
            update_job(job["id"], "completed", result={"stats": {"config_hash": "stalehash0000"}})
            assert get_outdated_jobs_count(current_hash) == 1

        with patch(
            "translator.translate_file",
            side_effect=_translation(out_path, format="ass", config_hash=current_hash),
        ):
            resp = client.post("/api/v1/retranslate/batch")

        assert resp.status_code == 202
        with client.application.app_context():
            from db.jobs import get_outdated_jobs_count

            # Job now carries the current hash -> no longer outdated.
            assert get_outdated_jobs_count(current_hash) == 0


class TestRetranslateUsesItemLanguage:
    """#254: re-translation removed the sidecar of the hidden global target
    ('de') and kept the real one, then translated toward 'de' as well."""

    _RU = {"target_languages": ["ru"], "target_language_names": ["Russian"]}

    @pytest.fixture(autouse=True)
    def _own_media_root(self, tmp_path, monkeypatch):
        """The replaced target goes to the trash under the media root: keep it in tmp_path."""
        monkeypatch.setenv("SUBLARR_MEDIA_PATH", str(tmp_path))
        from config import reload_settings

        reload_settings()
        yield
        monkeypatch.undo()
        reload_settings()

    def _media(self, tmp_path):
        media = tmp_path / "ep.mkv"
        media.write_text("x")
        for name in ("ep.ru.srt", "ep.de.srt"):
            (tmp_path / name).write_text("1")
        return media

    def test_single_wanted_item_replaces_its_own_language(self, client, tmp_path, monkeypatch):
        _run_sync(monkeypatch)
        media = self._media(tmp_path)
        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
            item_id, _ = upsert_wanted_item(
                item_type="episode", file_path=str(media), target_language="ru"
            )
        with (
            patch("db.jobs.get_job", return_value=None),
            patch("db.jobs.create_job", wraps=__import__("db.jobs").jobs.create_job) as cj,
            patch(
                "routes.translate.retranslate._run_job",
                side_effect=_translation(tmp_path / "ep.ru.ass", format="ass"),
            ),
        ):
            resp = client.post(f"/api/v1/retranslate/{item_id}")
        assert resp.status_code == 202
        assert (tmp_path / "ep.ru.ass").read_text() == "new translation"
        assert not (tmp_path / "ep.ru.srt").exists()
        assert (tmp_path / "ep.de.srt").exists()
        assert cj.call_args.kwargs["arr_context"]["translate_to"] == "ru"

    def test_service_retranslate_item_replaces_its_own_language(self, client, tmp_path):
        media = self._media(tmp_path)
        with client.application.app_context():
            item_id, _ = upsert_wanted_item(
                item_type="episode", file_path=str(media), target_language="ru"
            )
            from services import retranslation

            with (
                patch("db.jobs.create_job", wraps=__import__("db.jobs").jobs.create_job) as cj,
                patch("threading.Thread") as thread,
                patch(
                    "services.retranslation.run_job",
                    side_effect=_translation(tmp_path / "ep.ru.ass"),
                ),
            ):
                thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
                assert retranslation.retranslate_item(item_id)
        assert (tmp_path / "ep.ru.ass").read_text() == "new translation"
        assert not (tmp_path / "ep.ru.srt").exists()
        assert (tmp_path / "ep.de.srt").exists()
        assert cj.call_args.kwargs["arr_context"]["translate_to"] == "ru"

    def test_batch_uses_the_profile_language(self, client, tmp_path, monkeypatch):
        _run_sync(monkeypatch)
        media = self._media(tmp_path)
        with client.application.app_context():
            save_config_entry("translation_enabled", "true")
        with (
            patch("db.jobs.get_outdated_jobs", return_value=[{"file_path": str(media)}]),
            patch("translator.target_resolution.get_profile_for_item", return_value=self._RU),
            patch(
                "translator.translate_file",
                side_effect=_translation(tmp_path / "ep.ru.ass", format="ass"),
            ) as tf,
            patch("services.mt_provisional.record_mt_output") as rec,
        ):
            resp = client.post("/api/v1/retranslate/batch")
        assert resp.status_code == 202
        assert (tmp_path / "ep.ru.ass").read_text() == "new translation"
        assert not (tmp_path / "ep.ru.srt").exists()
        assert (tmp_path / "ep.de.srt").exists()
        assert tf.call_args.kwargs["target_language"] == "ru"
        assert rec.call_args.args[2] == "ru"


def test_batch_records_actual_ass_format_when_stats_omit_it(client, tmp_path, monkeypatch):
    from db.models.providers import SubtitleDownload
    from extensions import db

    _run_sync(monkeypatch)
    video = tmp_path / "ep.mkv"
    video.write_text("video")
    target = video.with_suffix(".de.ASS")
    target.write_text("old")
    with client.application.app_context():
        save_config_entry("translation_enabled", "true")
    with (
        patch("db.jobs.get_outdated_jobs", return_value=[{"file_path": str(video)}]),
        patch("translator.translate_file", side_effect=_translation(target)),
    ):
        response = client.post("/api/v1/retranslate/batch")
    assert response.status_code == 202
    with client.application.app_context():
        row = db.session.query(SubtitleDownload).filter_by(source="machine_translation").one()
        assert row.format == "ass"
