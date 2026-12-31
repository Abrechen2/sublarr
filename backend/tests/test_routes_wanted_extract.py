"""Tests for routes/wanted/{extract,batch_extract,batch_probe}.py — extract + batch endpoints."""

import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from app import create_app
from db import get_db
from routes.batch_state import (
    _batch_extract_lock,
    _batch_extract_state,
    _batch_probe_lock,
    _batch_probe_state,
)

# ---------------------------------------------------------------------------
# Patch targets
#
# Top-level imports in extract.py (emit_event, log_activity, remove_subtitle_stream,
# remove_subtitle_streams, socketio) are bound at import time, so they must be
# patched on the module object: "routes.wanted.extract.<name>".
#
# Lazy imports inside function bodies (ass_utils, config, db.wanted, translator)
# are resolved at call time, so they are patched at the source module.
# ---------------------------------------------------------------------------

# -- lazy (patched at source) --
P_GET_MEDIA = "ass_utils.get_media_streams"
P_SELECT_BEST = "ass_utils.select_best_subtitle_stream"
P_EXTRACT_STREAM = "ass_utils.extract_subtitle_stream"
P_HAS_TARGET_AUDIO = "ass_utils.has_target_language_audio"
P_GET_SUB_OUT_PATH = "ass_utils.get_subtitle_stream_output_path"
P_GET_SETTINGS = "config.get_settings"
P_GET_WANTED_ITEM = "db.wanted.get_wanted_item"
P_GET_WANTED_ITEMS = "db.wanted.get_wanted_items"
P_UPDATE_EXISTING_SUB = "db.wanted.update_existing_sub"
P_UPDATE_STATUS = "db.wanted.update_wanted_status"
P_OUTPUT_FOR_LANG = "translator.get_output_path_for_lang"

# -- top-level (patched on module object) --
# The single-extract route + _extract_embedded_sub helper live in
# routes.wanted.extract. _run_batch_extract moved to routes.wanted.batch_extract,
# _run_batch_probe to routes.wanted.batch_probe (B1E split, 2026-04-18).
# Each module imports emit_event/socketio/remux independently, so patches must
# target the module where the function under test was defined.
_M = "routes.wanted.extract"
P_REMOVE_STREAM = f"{_M}.remove_subtitle_stream"

# _extract_embedded_sub's implementation moved to
# services.embedded_extractor.extract_embedded_sub (2026-07-02); its
# top-level imports (emit_event, log_activity, submit_background) are now
# bound there.
P_EMIT_EVENT = "services.embedded_extractor.emit_event"
P_LOG_ACTIVITY = "services.embedded_extractor.log_activity"

_M_BE = "routes.wanted.batch_extract"
P_EMIT_EVENT_BE = f"{_M_BE}.emit_event"
P_SOCKETIO_BE = f"{_M_BE}.socketio"

_M_BP = "routes.wanted.batch_probe"
P_EMIT_EVENT_BP = f"{_M_BP}.emit_event"
P_SOCKETIO_BP = f"{_M_BP}.socketio"

# After the 2026-05-01 refactor the actual remux helpers live in the shared
# services.embedded_extractor module — both the auto path
# (_extract_embedded_sub) and the UI batch-probe path call into it.
# Patches on top-level imports must target this module.
_M_SVC = "services.embedded_extractor"
P_REMOVE_STREAMS_BP = f"{_M_SVC}.remove_subtitle_streams"
P_REMOVE_STREAMS_SVC = f"{_M_SVC}.remove_subtitle_streams"
P_TRASH_SIDECARS_SVC = f"{_M_SVC}.trash_non_target_sidecars"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_FAKE_MKV = "/media/show/ep01.mkv"


def _insert_wanted(app, title="Ep", file_path=_FAKE_MKV, existing_sub="", status="wanted"):
    """Insert a wanted_item row and return its id."""
    with app.app_context():
        db = get_db()
        db.execute(
            text(
                "INSERT INTO wanted_items"
                " (title, file_path, item_type, target_language, status,"
                "  priority, error_count, existing_sub, added_at, updated_at)"
                " VALUES (:t, :fp, 'episode', 'de', :s,"
                "  'standard', 0, :es, datetime('now'), datetime('now'))"
            ),
            {"t": title, "fp": file_path, "s": status, "es": existing_sub},
        )
        db.commit()
        row = db.execute(text("SELECT id FROM wanted_items ORDER BY id DESC LIMIT 1")).fetchone()
        return row[0]


@pytest.fixture
def app_client(temp_db):
    """Flask app + test client sharing the same DB."""
    app = create_app(testing=True)
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    with app.test_client() as client:
        yield app, client


@pytest.fixture(autouse=True)
def _reset_batch_state():
    """Ensure batch state is clean before and after each test."""
    for state, lock in [
        (_batch_extract_state, _batch_extract_lock),
        (_batch_probe_state, _batch_probe_lock),
    ]:
        with lock:
            state["running"] = False
            state["total"] = 0
            state["processed"] = 0
            state.pop("succeeded", None)
            state.pop("found", None)
            state.pop("extracted", None)
            state["failed"] = 0
            state.pop("skipped", None)
            state["current_item"] = None
    yield
    for state, lock in [
        (_batch_extract_state, _batch_extract_lock),
        (_batch_probe_state, _batch_probe_lock),
    ]:
        with lock:
            state["running"] = False


# ===========================================================================
# POST /api/v1/wanted/<item_id>/extract — single-item extract
# ===========================================================================


class TestExtractEmbeddedSubEndpoint:
    """Tests for the POST /api/v1/wanted/<item_id>/extract route."""

    def test_item_not_found(self, app_client):
        _, client = app_client
        resp = client.post("/api/v1/wanted/99999/extract")
        assert resp.status_code == 404
        assert "Item not found" in resp.get_json()["error"]

    def test_file_not_found(self, app_client):
        app, client = app_client
        item_id = _insert_wanted(app, file_path="/nonexistent/video.mkv")
        resp = client.post(f"/api/v1/wanted/{item_id}/extract")
        assert resp.status_code == 404
        assert "File not found" in resp.get_json()["error"]

    def test_file_not_video_container(self, app_client, tmp_path):
        txt_file = tmp_path / "notes.txt"
        txt_file.write_text("not a video")
        app, client = app_client
        item_id = _insert_wanted(app, file_path=str(txt_file))
        resp = client.post(f"/api/v1/wanted/{item_id}/extract")
        assert resp.status_code == 400
        assert "not a video container" in resp.get_json()["error"]

    def test_no_subtitle_stream_found(self, app_client, tmp_path):
        """Helper raises LookupError → route returns 404 with the exception text."""
        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")
        app, client = app_client
        item_id = _insert_wanted(app, file_path=str(mkv))

        with patch(
            f"{_M}._extract_embedded_sub",
            side_effect=LookupError(f"No suitable subtitle stream found in {mkv}"),
        ):
            resp = client.post(f"/api/v1/wanted/{item_id}/extract")
        assert resp.status_code == 404
        assert "No suitable subtitle stream" in resp.get_json()["error"]

    def test_successful_extraction_delegates_to_helper(self, app_client, tmp_path):
        """Route is a thin wrapper around _extract_embedded_sub; verify pass-through."""
        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")
        app, client = app_client
        item_id = _insert_wanted(app, file_path=str(mkv))

        helper_result = {
            "status": "extracted",
            "output_path": "/media/show/ep01.eng.ass",
            "format": "ass",
            "language": "eng",
            "extracted_count": 2,
            "sidecars_trashed": 1,
        }
        with patch(f"{_M}._extract_embedded_sub", return_value=helper_result) as mock_helper:
            resp = client.post(f"/api/v1/wanted/{item_id}/extract")

        assert resp.status_code == 200
        assert resp.get_json() == helper_result
        mock_helper.assert_called_once_with(item_id, str(mkv), auto_translate=False)

    def test_legacy_request_params_silently_ignored(self, app_client, tmp_path):
        """`stream_index` and `target_language` are accepted for backward compat
        but no longer alter behaviour — the new pipeline always extracts every
        text-based stream and labels each by its actual source language."""
        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")
        app, client = app_client
        item_id = _insert_wanted(app, file_path=str(mkv))

        helper_result = {
            "status": "extracted",
            "output_path": "/media/show/ep01.jpn.srt",
            "format": "srt",
            "language": "jpn",
            "extracted_count": 1,
            "sidecars_trashed": 0,
        }
        with patch(f"{_M}._extract_embedded_sub", return_value=helper_result) as mock_helper:
            resp = client.post(
                f"/api/v1/wanted/{item_id}/extract",
                json={"stream_index": 1, "target_language": "en"},
            )

        assert resp.status_code == 200
        # Request fields don't reach the helper — call shape is fixed.
        mock_helper.assert_called_once_with(item_id, str(mkv), auto_translate=False)

    def test_empty_file_path(self, app_client):
        """Item with empty file_path returns 404."""
        app, client = app_client
        item_id = _insert_wanted(app, file_path="")
        resp = client.post(f"/api/v1/wanted/{item_id}/extract")
        assert resp.status_code == 404


# ===========================================================================
# POST /api/v1/wanted/batch-extract
# ===========================================================================


class TestBatchExtract:
    """Tests for the POST /api/v1/wanted/batch-extract route."""

    def test_batch_extract_with_item_ids(self, app_client):
        app, client = app_client
        item_id = _insert_wanted(app, existing_sub="embedded_ass")

        with patch("routes.wanted.batch_extract.submit_background") as mock_submit:
            resp = client.post(
                "/api/v1/wanted/batch-extract",
                json={"item_ids": [item_id]},
            )

        assert resp.status_code == 202
        data = resp.get_json()
        assert data["status"] == "started"
        assert data["total_items"] == 1
        mock_submit.assert_called_once()

    def test_batch_extract_with_series_id(self, app_client):
        app, client = app_client
        _insert_wanted(app, title="Ep1")

        with patch("routes.wanted.batch_extract.submit_background"):
            resp = client.post(
                "/api/v1/wanted/batch-extract",
                json={"series_id": 1},
            )

        # May return 202 (started) or 200 (nothing_to_do) depending on DB
        assert resp.status_code in (200, 202)

    def test_batch_extract_auto_discover_embedded(self, app_client):
        """Empty body discovers items with embedded_ass / embedded_srt / empty existing_sub."""
        app, client = app_client
        _insert_wanted(app, title="Embedded", existing_sub="embedded_srt")
        _insert_wanted(app, title="Empty", existing_sub="")

        with patch("routes.wanted.batch_extract.submit_background"):
            resp = client.post("/api/v1/wanted/batch-extract", json={})

        assert resp.status_code == 202
        data = resp.get_json()
        assert data["total_items"] >= 2

    def test_batch_extract_excludes_sidecar(self, app_client):
        """Items with existing_sub='ass' or 'srt' are excluded from auto-discovery."""
        app, client = app_client
        _insert_wanted(app, title="Has Sidecar", existing_sub="ass")

        with patch("routes.wanted.batch_extract.submit_background"):
            resp = client.post("/api/v1/wanted/batch-extract", json={})

        data = resp.get_json()
        assert data.get("status") == "nothing_to_do" or data.get("total_items", 0) == 0

    def test_batch_extract_nothing_eligible(self, app_client):
        _, client = app_client
        resp = client.post("/api/v1/wanted/batch-extract", json={})
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["status"] == "nothing_to_do"

    def test_batch_extract_conflict_already_running(self, app_client):
        app, client = app_client
        item_id = _insert_wanted(app)
        with _batch_extract_lock:
            _batch_extract_state["running"] = True
        try:
            resp = client.post(
                "/api/v1/wanted/batch-extract",
                json={"item_ids": [item_id]},
            )
            assert resp.status_code == 409
            assert "already running" in resp.get_json()["error"]
        finally:
            with _batch_extract_lock:
                _batch_extract_state["running"] = False

    def test_batch_extract_auto_translate_flag(self, app_client):
        app, client = app_client
        item_id = _insert_wanted(app)

        with patch("routes.wanted.batch_extract.submit_background") as mock_submit:
            resp = client.post(
                "/api/v1/wanted/batch-extract",
                json={"item_ids": [item_id], "auto_translate": True},
            )

        assert resp.status_code == 202
        # submit_background(_run_batch_extract, item_ids, auto_translate, app)
        submit_args = mock_submit.call_args[0]
        assert submit_args[2] is True  # auto_translate


# ===========================================================================
# GET /api/v1/wanted/batch-extract/status
# ===========================================================================


class TestBatchExtractStatus:
    def test_returns_state(self, app_client):
        _, client = app_client
        resp = client.get("/api/v1/wanted/batch-extract/status")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "running" in data
        assert data["running"] is False

    def test_returns_in_progress_state(self, app_client):
        _, client = app_client
        with _batch_extract_lock:
            _batch_extract_state.update(
                {"running": True, "total": 10, "processed": 3, "succeeded": 2, "failed": 1}
            )
        try:
            resp = client.get("/api/v1/wanted/batch-extract/status")
            data = resp.get_json()
            assert data["running"] is True
            assert data["total"] == 10
            assert data["processed"] == 3
        finally:
            with _batch_extract_lock:
                _batch_extract_state["running"] = False


# ===========================================================================
# POST /api/v1/wanted/batch-probe
# ===========================================================================


class TestBatchProbe:
    def test_batch_probe_starts(self, app_client):
        app, client = app_client
        _insert_wanted(app, title="Probe Me", existing_sub="")

        with patch("routes.wanted.batch_probe.submit_background"):
            resp = client.post("/api/v1/wanted/batch-probe", json={})

        assert resp.status_code == 202
        data = resp.get_json()
        assert data["status"] == "started"
        assert data["total_items"] >= 1

    def test_batch_probe_nothing_to_probe(self, app_client):
        app, client = app_client
        _insert_wanted(app, title="Already Probed", existing_sub="ass")

        resp = client.post("/api/v1/wanted/batch-probe", json={})
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["status"] == "nothing_to_probe"

    def test_batch_probe_empty_db(self, app_client):
        _, client = app_client
        resp = client.post("/api/v1/wanted/batch-probe", json={})
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["status"] == "nothing_to_probe"

    def test_batch_probe_conflict_already_running(self, app_client):
        _, client = app_client
        with _batch_probe_lock:
            _batch_probe_state["running"] = True
        try:
            resp = client.post("/api/v1/wanted/batch-probe", json={})
            assert resp.status_code == 409
            assert "already running" in resp.get_json()["error"]
        finally:
            with _batch_probe_lock:
                _batch_probe_state["running"] = False

    def test_batch_probe_with_series_id(self, app_client):
        app, client = app_client
        _insert_wanted(app, title="Series Ep", existing_sub="")

        with patch("routes.wanted.batch_probe.submit_background"):
            resp = client.post("/api/v1/wanted/batch-probe", json={"series_id": 1})

        assert resp.status_code in (200, 202)


# ===========================================================================
# GET /api/v1/wanted/batch-probe/status
# ===========================================================================


class TestBatchProbeStatus:
    def test_returns_state(self, app_client):
        _, client = app_client
        resp = client.get("/api/v1/wanted/batch-probe/status")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "running" in data

    def test_returns_in_progress_state(self, app_client):
        _, client = app_client
        with _batch_probe_lock:
            _batch_probe_state.update(
                {"running": True, "total": 5, "processed": 2, "found": 1, "extracted": 1}
            )
        try:
            resp = client.get("/api/v1/wanted/batch-probe/status")
            data = resp.get_json()
            assert data["running"] is True
            assert data["total"] == 5
        finally:
            with _batch_probe_lock:
                _batch_probe_state["running"] = False


# ===========================================================================
# _remove_stream_from_container helper
# ===========================================================================


class TestRemoveStreamFromContainer:
    """Unit tests for the _remove_stream_from_container helper."""

    def test_missing_stream_index(self):
        """Logs a warning and returns when stream_index is None."""
        from routes.wanted.extract import _remove_stream_from_container

        # Should not raise
        _remove_stream_from_container("/fake/video.mkv", {})

    def test_successful_removal(self):
        from routes.wanted.extract import _remove_stream_from_container

        stream_info = {"stream_index": 3, "sub_index": 1}
        with (
            patch(P_GET_SETTINGS) as mock_settings,
            patch(P_REMOVE_STREAM, return_value="/backup/path") as mock_remove,
        ):
            mock_settings.return_value = MagicMock(
                remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            _remove_stream_from_container("/fake/video.mkv", stream_info)

        mock_remove.assert_called_once_with(
            video_path="/fake/video.mkv",
            stream_index=3,
            subtitle_track_index=1,
            use_reflink=True,
            trash_dir=".sublarr",
        )

    def test_remux_error_handled(self):
        from remux import RemuxError
        from routes.wanted.extract import _remove_stream_from_container

        stream_info = {"stream_index": 3, "sub_index": 0}
        with (
            patch(P_GET_SETTINGS) as mock_settings,
            patch(P_REMOVE_STREAM, side_effect=RemuxError("ffmpeg fail")),
        ):
            mock_settings.return_value = MagicMock(
                remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            # Should not raise
            _remove_stream_from_container("/fake/video.mkv", stream_info)

    def test_unexpected_error_handled(self):
        from routes.wanted.extract import _remove_stream_from_container

        stream_info = {"stream_index": 3, "sub_index": 0}
        with (
            patch(P_GET_SETTINGS) as mock_settings,
            patch(P_REMOVE_STREAM, side_effect=OSError("disk fail")),
        ):
            mock_settings.return_value = MagicMock(
                remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            # Should not raise
            _remove_stream_from_container("/fake/video.mkv", stream_info)

    def test_default_sub_index(self):
        """sub_index defaults to 0 when missing from stream_info."""
        from routes.wanted.extract import _remove_stream_from_container

        stream_info = {"stream_index": 5}  # no sub_index key
        with (
            patch(P_GET_SETTINGS) as mock_settings,
            patch(P_REMOVE_STREAM, return_value="/bak") as mock_remove,
        ):
            mock_settings.return_value = MagicMock(
                remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            _remove_stream_from_container("/fake/video.mkv", stream_info)

        assert mock_remove.call_args[1]["subtitle_track_index"] == 0


# ===========================================================================
# _extract_embedded_sub helper (standalone, outside request context)
# ===========================================================================


class TestExtractEmbeddedSubHelper:
    """Unit tests for the _extract_embedded_sub standalone helper."""

    @pytest.fixture(autouse=True)
    def _profile_keeps_english(self):
        """These scenarios extract an English track for a German item. Since
        the language filter only tracks in the profile's keep-set are
        extracted, so the profile here keeps English as a source too."""
        with patch("services.embedded_extractor.compute_keep_langs", return_value={"de", "en"}):
            yield

    def test_item_not_found_raises(self, app_client):
        """FileNotFoundError, not ValueError — the drain worker treats it as
        terminal instead of retrying a vanished item daily (2026-08-27)."""
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value=None),
            pytest.raises(FileNotFoundError, match="no longer exists"),
        ):
            _extract_embedded_sub(999, "/fake/file.mkv")

    def test_file_not_found_raises(self, app_client):
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            pytest.raises(FileNotFoundError),
        ):
            _extract_embedded_sub(1, "/nonexistent/file.mkv")

    def test_non_video_raises(self, app_client, tmp_path):
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        txt = tmp_path / "notes.txt"
        txt.write_text("hi")

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            pytest.raises(ValueError, match="not a video container"),
        ):
            _extract_embedded_sub(1, str(txt))

    def test_no_subtitle_stream_raises(self, app_client, tmp_path):
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            patch(P_GET_MEDIA, return_value={"streams": []}),
            patch(P_SELECT_BEST, return_value=None),
            pytest.raises(LookupError, match="No suitable subtitle"),
        ):
            _extract_embedded_sub(1, str(mkv))

    def test_successful_extraction(self, app_client, tmp_path):
        """Extracting a single English ASS stream succeeds via the shared
        embedded_extractor pipeline.

        After the 2026-05-01 refactor the auto path no longer calls
        ``select_best_subtitle_stream`` — instead it walks every text
        stream returned by ffprobe, extracts each one to its
        per-language sidecar, then picks the primary based on
        ``target_language``. The probe data therefore needs at least
        one real subtitle stream entry.
        """
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")

        sidecar_path = tmp_path / "video.eng.ass"
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_GET_SUB_OUT_PATH, return_value=str(sidecar_path)),
            patch(P_EXTRACT_STREAM),
            patch(P_REMOVE_STREAMS_SVC, return_value="/bak"),
            patch(P_TRASH_SIDECARS_SVC, return_value=[]),
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_UPDATE_STATUS),
            patch(P_EMIT_EVENT),
            patch(P_LOG_ACTIVITY),
        ):
            result = _extract_embedded_sub(1, str(mkv))

        assert result["status"] == "extracted"
        assert result["format"] == "ass"
        assert result["output_path"] == str(sidecar_path)

    def test_auto_translate_srt(self, app_client, tmp_path):
        """auto_translate=True starts a background translation thread for SRT."""
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")

        sidecar_path = tmp_path / "video.eng.srt"
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "subrip",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_GET_SUB_OUT_PATH, return_value=str(sidecar_path)),
            patch(P_EXTRACT_STREAM),
            patch(P_REMOVE_STREAMS_SVC, return_value="/bak"),
            patch(P_TRASH_SIDECARS_SVC, return_value=[]),
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_UPDATE_STATUS),
            patch(P_EMIT_EVENT),
            patch(P_LOG_ACTIVITY),
            patch("services.embedded_extractor.submit_background") as mock_submit,
        ):
            result = _extract_embedded_sub(1, str(mkv), auto_translate=True)

        assert result["format"] == "srt"
        mock_submit.assert_called_once()

    def test_auto_translate_not_triggered_for_ass(self, app_client, tmp_path):
        """auto_translate=True does NOT start translation for ASS format."""
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        mkv = tmp_path / "video.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3")

        sidecar_path = tmp_path / "video.eng.ass"
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_GET_SUB_OUT_PATH, return_value=str(sidecar_path)),
            patch(P_EXTRACT_STREAM),
            patch(P_REMOVE_STREAMS_SVC, return_value="/bak"),
            patch(P_TRASH_SIDECARS_SVC, return_value=[]),
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_UPDATE_STATUS),
            patch(P_EMIT_EVENT),
            patch(P_LOG_ACTIVITY),
            patch("services.embedded_extractor.submit_background") as mock_submit,
        ):
            _extract_embedded_sub(1, str(mkv), auto_translate=True)

        mock_submit.assert_not_called()

    def test_empty_file_path_raises(self, app_client):
        app, _ = app_client
        from routes.wanted.extract import _extract_embedded_sub

        with (
            app.app_context(),
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "target_language": "de"}),
            pytest.raises(FileNotFoundError),
        ):
            _extract_embedded_sub(1, "")


# ===========================================================================
# _run_batch_extract background thread
# ===========================================================================


class TestRunBatchExtract:
    """Unit tests for the _run_batch_extract background function."""

    def test_successful_run(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": "/f.mkv"}),
            patch("routes.wanted.extract._extract_embedded_sub") as mock_extract,
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            _run_batch_extract([1], False, app)

        mock_extract.assert_called_once_with(1, "/f.mkv", False)
        with _batch_extract_lock:
            assert _batch_extract_state["running"] is False
            assert _batch_extract_state["succeeded"] == 1
            assert _batch_extract_state["failed"] == 0

    def test_lookup_error_clears_embedded_flag(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": "/f.mkv"}),
            patch(
                "routes.wanted.extract._extract_embedded_sub", side_effect=LookupError("no stream")
            ),
            patch(P_UPDATE_EXISTING_SUB) as mock_clear,
            patch(P_UPDATE_STATUS) as mock_status,
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            _run_batch_extract([1], False, app)

        mock_clear.assert_called_once_with(1, "")
        mock_status.assert_called_once_with(1, "wanted")
        with _batch_extract_lock:
            assert _batch_extract_state["failed"] == 1

    def test_file_not_found_clears_embedded_flag(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": ""}),
            patch(
                "routes.wanted.extract._extract_embedded_sub", side_effect=FileNotFoundError("gone")
            ),
            patch(P_UPDATE_EXISTING_SUB) as mock_clear,
            patch(P_UPDATE_STATUS) as mock_status,
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            _run_batch_extract([1], False, app)

        mock_clear.assert_called_once_with(1, "")
        mock_status.assert_called_once_with(1, "wanted")

    def test_unexpected_error_increments_failed(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": "/f.mkv"}),
            patch("routes.wanted.extract._extract_embedded_sub", side_effect=RuntimeError("boom")),
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            _run_batch_extract([1], False, app)

        with _batch_extract_lock:
            assert _batch_extract_state["failed"] == 1
            assert _batch_extract_state["succeeded"] == 0

    def test_multiple_items_mixed_results(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        items = {
            1: {"id": 1, "title": "OK", "file_path": "/ok.mkv"},
            2: {"id": 2, "title": "Fail", "file_path": "/fail.mkv"},
            3: {"id": 3, "title": "Also OK", "file_path": "/also.mkv"},
        }

        def fake_extract(item_id, fp, auto):
            if item_id == 2:
                raise LookupError("no stream")

        with (
            patch(P_GET_WANTED_ITEM, side_effect=lambda iid: items.get(iid)),
            patch("routes.wanted.extract._extract_embedded_sub", side_effect=fake_extract),
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_UPDATE_STATUS),
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            _run_batch_extract([1, 2, 3], False, app)

        with _batch_extract_lock:
            assert _batch_extract_state["total"] == 3
            assert _batch_extract_state["processed"] == 3
            assert _batch_extract_state["succeeded"] == 2
            assert _batch_extract_state["failed"] == 1

    def test_emits_progress_and_completion(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": "/f.mkv"}),
            patch("routes.wanted.extract._extract_embedded_sub"),
            patch(P_SOCKETIO_BE) as mock_sio,
            patch(P_EMIT_EVENT_BE) as mock_emit,
        ):
            _run_batch_extract([1], False, app)

        # Progress event via socketio
        mock_sio.emit.assert_called()
        assert mock_sio.emit.call_args_list[0][0][0] == "batch_extract_progress"
        # Completion event via emit_event
        mock_emit.assert_called_once()
        assert mock_emit.call_args[0][0] == "batch_extract_completed"

    def test_db_update_failure_on_clear(self, app_client):
        """DB failure when clearing embedded flag is silently logged."""
        app, _ = app_client
        from routes.wanted.batch_extract import _run_batch_extract

        with (
            patch(P_GET_WANTED_ITEM, return_value={"id": 1, "title": "Ep", "file_path": "/f.mkv"}),
            patch(
                "routes.wanted.extract._extract_embedded_sub", side_effect=LookupError("no stream")
            ),
            patch(P_UPDATE_EXISTING_SUB, side_effect=Exception("db down")),
            patch(P_UPDATE_STATUS),
            patch(P_SOCKETIO_BE),
            patch(P_EMIT_EVENT_BE),
        ):
            # Should not raise despite DB failure
            _run_batch_extract([1], False, app)

        with _batch_extract_lock:
            assert _batch_extract_state["failed"] == 1


# ===========================================================================
# _run_batch_probe background thread
# ===========================================================================


class TestRunBatchProbe:
    """Unit tests for the _run_batch_probe background function."""

    @pytest.fixture(autouse=True)
    def _profile_keeps_english(self):
        """See TestExtractEmbeddedSubHelper: the English track is only
        extracted when the profile keeps English."""
        with patch("routes.wanted.batch_probe.compute_keep_langs", return_value={"de", "en"}):
            yield

    def test_target_language_audio_skipped(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]
        probe_data = {"streams": []}

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=True),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["skipped"] == 1
            assert _batch_probe_state["processed"] == 1

    def test_no_text_subs_skipped(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]
        # Only PGS subtitle (not text-based)
        probe_data = {
            "streams": [{"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle", "index": 2}]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["skipped"] == 1

    def test_successful_extraction_with_target_lang_ass(self, app_client, tmp_path):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        target_ass = tmp_path / "video.de.ass"

        video = tmp_path / "video.mkv"
        video.touch()
        items = [{"id": 1, "file_path": str(video), "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "deu"},
                }
            ]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_EXTRACT_STREAM) as mock_ext,
            patch(P_GET_SUB_OUT_PATH, return_value=str(target_ass)),
            patch(P_UPDATE_EXISTING_SUB) as mock_update,
            patch(P_REMOVE_STREAMS_BP),
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(
                scan_metadata_max_workers=1, remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            # Simulate extraction creating the target-lang file
            mock_ext.side_effect = lambda fp, si, out: target_ass.write_text(
                "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hallo\n"
            )
            _run_batch_probe(items, app)

        mock_update.assert_called_once_with(1, "ass")
        with _batch_probe_lock:
            assert _batch_probe_state["found"] == 1

    def test_successful_extraction_with_target_lang_srt(self, app_client, tmp_path):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        target_srt = tmp_path / "video.de.SRT"

        video = tmp_path / "video.mkv"
        video.touch()
        items = [{"id": 1, "file_path": str(video), "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "subrip",
                    "index": 2,
                    "tags": {"language": "deu"},
                }
            ]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_EXTRACT_STREAM) as mock_ext,
            patch(P_GET_SUB_OUT_PATH, return_value=str(target_srt)),
            patch(P_UPDATE_EXISTING_SUB) as mock_update,
            patch(P_REMOVE_STREAMS_BP),
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(
                scan_metadata_max_workers=1, remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            mock_ext.side_effect = lambda fp, si, out: target_srt.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"
            )
            _run_batch_probe(items, app)

        mock_update.assert_called_once_with(1, "srt")
        with _batch_probe_lock:
            assert _batch_probe_state["found"] == 1

    def test_extraction_failure_skips(self, app_client, tmp_path):
        """When extraction of all streams fails, item is counted as skipped."""
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_EXTRACT_STREAM, side_effect=RuntimeError("ffmpeg fail")),
            patch(P_GET_SUB_OUT_PATH, return_value=str(tmp_path / "out.ass")),
            patch(P_OUTPUT_FOR_LANG, return_value=str(tmp_path / "fake.ass")),
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["skipped"] == 1

    def test_probe_failure_increments_failed(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]

        with (
            patch(P_GET_MEDIA, side_effect=RuntimeError("ffprobe died")),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["failed"] == 1

    def test_ffprobe_returns_none(self, app_client):
        """When ffprobe returns None, should count as failed."""
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]

        with (
            patch(P_GET_MEDIA, return_value=None),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["failed"] == 1

    def test_existing_output_file_skips_extraction(self, app_client, tmp_path):
        """When the output file already exists, extraction is skipped AND the
        stream stays in the container (issue #159: pre-existing sidecars used
        to re-trigger a container remux on every run)."""
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        existing_file = tmp_path / "video.ENG.ASS"
        existing_file.write_text(
            "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n"
        )

        video = tmp_path / "video.mkv"
        video.touch()
        items = [{"id": 1, "file_path": str(video), "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_EXTRACT_STREAM) as mock_ext,
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_REMOVE_STREAMS_BP) as mock_remux,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(
                scan_metadata_max_workers=1, remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            _run_batch_probe(items, app)

        # Extraction should NOT have been called (file already exists)
        mock_ext.assert_not_called()
        # And the container must NOT be rewritten — nothing was extracted in
        # this pass, so there is nothing that may be removed.
        mock_remux.assert_not_called()

    def test_emits_completion_event_with_duration(self, app_client):
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]

        with (
            patch(P_GET_MEDIA, return_value=None),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP) as mock_emit,
        ):
            mock_s.return_value = MagicMock(scan_metadata_max_workers=1)
            _run_batch_probe(items, app)

        mock_emit.assert_called_once()
        event_name, event_data = mock_emit.call_args[0]
        assert event_name == "batch_probe_completed"
        assert "duration_ms" in event_data

    def test_remux_failure_continues(self, app_client, tmp_path):
        """Container removal failure does not abort the batch."""
        app, _ = app_client
        from remux import RemuxError
        from routes.wanted.batch_probe import _run_batch_probe

        target_ass = tmp_path / "video.de.ass"

        video = tmp_path / "video.mkv"
        video.touch()
        items = [{"id": 1, "file_path": str(video), "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "deu"},
                }
            ]
        }

        # Only a foreign track is eligible for removal under this profile.
        probe_data["streams"].append(
            {
                "codec_type": "subtitle",
                "codec_name": "subrip",
                "index": 3,
                "tags": {"language": "fra"},
            }
        )
        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(f"{_M_BP}.get_settings") as mock_s,
            patch("remux.get_media_streams", return_value=probe_data),
            patch(P_EXTRACT_STREAM) as mock_ext,
            patch(P_GET_SUB_OUT_PATH, return_value=str(target_ass)),
            patch(P_UPDATE_EXISTING_SUB),
            patch(P_REMOVE_STREAMS_BP, side_effect=RemuxError("mux fail")) as remux,
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(
                embedded_extract_remove_from_container=True,
                scan_metadata_max_workers=1,
                remux_use_reflink=True,
                remux_trash_dir=".sublarr",
            )
            mock_ext.side_effect = lambda fp, si, out: target_ass.write_text(
                "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hallo\n"
            )
            # Should not raise
            _run_batch_probe(items, app)

        remux.assert_called_once()
        with _batch_probe_lock:
            assert _batch_probe_state["found"] == 1

    def test_header_only_target_does_not_count_as_found(self, tmp_path):
        from routes.wanted.batch_probe import _update_item_db_state

        (tmp_path / "video.de.ass").write_text("[Script Info]")
        with (
            patch(P_UPDATE_EXISTING_SUB) as update,
            patch(f"{_M_BP}._bump_probe_state_counter") as bump,
        ):
            _update_item_db_state(1, str(tmp_path / "video.mkv"), "de")
        update.assert_not_called()
        bump.assert_called_once_with("extracted")

    def test_source_lang_extracted_counts_as_extracted(self, app_client, tmp_path):
        """When subs are extracted but NOT target-lang, counts as 'extracted' (needs translation)."""
        app, _ = app_client
        from routes.wanted.batch_probe import _run_batch_probe

        items = [{"id": 1, "file_path": "/f.mkv", "title": "Ep", "target_language": "de"}]
        probe_data = {
            "streams": [
                {
                    "codec_type": "subtitle",
                    "codec_name": "ass",
                    "index": 2,
                    "tags": {"language": "eng"},
                }
            ]
        }

        with (
            patch(P_GET_MEDIA, return_value=probe_data),
            patch(P_HAS_TARGET_AUDIO, return_value=False),
            patch(P_GET_SETTINGS) as mock_s,
            patch(P_EXTRACT_STREAM),
            patch(P_GET_SUB_OUT_PATH, return_value=str(tmp_path / "out.ass")),
            patch(P_OUTPUT_FOR_LANG, return_value=str(tmp_path / "nonexistent.ass")),
            patch(P_REMOVE_STREAMS_BP),
            patch(P_SOCKETIO_BP),
            patch(P_EMIT_EVENT_BP),
        ):
            mock_s.return_value = MagicMock(
                scan_metadata_max_workers=1, remux_use_reflink=True, remux_trash_dir=".sublarr"
            )
            _run_batch_probe(items, app)

        with _batch_probe_lock:
            assert _batch_probe_state["extracted"] == 1
            assert _batch_probe_state["found"] == 0


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("batch-extract", '{"item_ids":[]}'),
        ("batch-extract", '{"item_ids":"12"}'),
        ("batch-extract", '{"auto_translate":"false"}'),
        ("batch-extract", '{"series_id":null}'),
        ("batch-probe", '{"item_ids":[1]}'),
        ("batch-probe", '{"series_id":1,"instance":"missing-instance"}'),
        ("batch-probe", '{"series_id":'),
        ("batch-search", '{"series_ids":null}'),
        ("batch-search", '{"item_ids":'),
    ],
)
def test_invalid_scope_never_runs_an_unfiltered_batch(app_client, route, body):
    from routes.batch_state import wanted_batch_state

    app, client = app_client
    _insert_wanted(app)
    try:
        with (
            patch("routes.wanted.batch_probe.submit_background") as probe,
            patch("routes.wanted.batch_extract.submit_background") as extract,
            patch("routes.wanted.search.submit_background") as search,
        ):
            resp = client.post(
                "/api/v1/wanted/" + route, data=body, content_type="application/json"
            )
            assert resp.status_code == 400
            for submit in (probe, extract, search):
                submit.assert_not_called()
    finally:
        wanted_batch_state["running"] = False


def test_duplicate_ids_are_extracted_only_once(app_client):
    app, client = app_client
    item = _insert_wanted(app)
    with patch("routes.wanted.batch_extract.submit_background") as submit:
        resp = client.post("/api/v1/wanted/batch-extract", json={"item_ids": [item, item]})
    assert resp.status_code == 202
    assert submit.call_args.args[1] == [item]


@pytest.mark.parametrize("route", ["batch-probe", "batch-extract", "batch-search"])
def test_worker_submission_failure_releases_slot(app_client, route):
    from routes.batch_state import wanted_batch_state

    app, client = app_client
    item = _insert_wanted(app)
    module = route.replace("-", "_") if route != "batch-search" else "search"
    payload = {} if route == "batch-probe" else {"item_ids": [item]}
    try:
        with patch(f"routes.wanted.{module}.submit_background", side_effect=RuntimeError("busy")):
            response = client.post("/api/v1/wanted/" + route, json=payload)
            assert response.status_code == 503
        with patch(f"routes.wanted.{module}.submit_background"):
            response = client.post("/api/v1/wanted/" + route, json=payload)
            assert response.status_code == 202
    finally:
        wanted_batch_state["running"] = False
