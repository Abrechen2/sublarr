"""Tool and editor backups must not sit next to the video.

A backup written as ``<base>.<lang>.bak.<ext>`` beside the episode is read by
Plex, Emby and Jellyfin as an extra subtitle track in "Bashkir" (``bak`` is
its ISO 639 code). The processor, sync and video-sync paths already keep their
single-slot backup in the hidden ``.sublarr/backups/`` folder; the editor and
tool routes and the health auto-fix must do the same. Backups written before
this change (old sibling layout) must still count for restore and must not be
replaced by a copy of an already edited file.
"""

import os

import pytest

SRT = "1\n00:00:01,000 --> 00:00:02,000\n[music] Hello\n\n"
EDITED = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n\n"


@pytest.fixture
def client(temp_db, tmp_path):
    os.environ["SUBLARR_MEDIA_PATH"] = str(tmp_path)
    from config import reload_settings

    reload_settings()
    from app import create_app

    app = create_app(testing=True)
    with app.test_client() as c, app.app_context():
        yield c
    del os.environ["SUBLARR_MEDIA_PATH"]
    reload_settings()


def _sub(tmp_path):
    path = tmp_path / "Show.S01E01.en.srt"
    path.write_text(SRT, encoding="utf-8")
    return path


def _sibling_baks(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir() if p.is_file() and ".bak." in p.name)


class TestToolBackupLocation:
    def test_create_backup_writes_into_hidden_folder(self, tmp_path):
        from routes.tools._helpers import _create_backup

        path = _sub(tmp_path)
        bak = _create_backup(str(path))

        assert bak == str(tmp_path / ".sublarr" / "backups" / "Show.S01E01.en.bak.srt")
        assert os.path.exists(bak)
        assert _sibling_baks(tmp_path) == [], "no backup beside the video"

    def test_existing_legacy_backup_is_kept_and_reused(self, tmp_path):
        from routes.tools._helpers import _create_backup

        path = _sub(tmp_path)
        legacy = tmp_path / "Show.S01E01.en.bak.srt"
        legacy.write_text("PRISTINE", encoding="utf-8")

        before = path.read_text(encoding="utf-8")
        bak = _create_backup(str(path))

        # The legacy original is never rewritten (package E); the state before
        # THIS change becomes a version in the hidden folder and is what the
        # action log references.
        assert legacy.read_text(encoding="utf-8") == "PRISTINE"
        assert "/.sublarr/backups/versions/" in bak.replace(os.sep, "/")
        assert open(bak, encoding="utf-8").read() == before
        assert not (tmp_path / ".sublarr" / "backups" / "Show.S01E01.en.bak.srt").exists()

    def test_editor_save_and_backup_read_use_hidden_folder(self, client, tmp_path):
        path = _sub(tmp_path)
        resp = client.put(
            "/api/v1/tools/content",
            json={
                "file_path": str(path),
                "content": EDITED,
                "last_modified": os.path.getmtime(path),
            },
        )
        assert resp.status_code == 200, resp.get_json()
        assert _sibling_baks(tmp_path) == []

        resp = client.get("/api/v1/tools/backup", query_string={"file_path": str(path)})
        assert resp.status_code == 200, resp.get_json()
        assert "[music] Hello" in resp.get_json()["content"]

    def test_backup_read_still_finds_legacy_sibling(self, client, tmp_path):
        path = _sub(tmp_path)
        (tmp_path / "Show.S01E01.en.bak.srt").write_text(SRT.replace("Hello", "Old"), "utf-8")

        resp = client.get("/api/v1/tools/backup", query_string={"file_path": str(path)})

        assert resp.status_code == 200, resp.get_json()
        assert "Old" in resp.get_json()["content"]


class TestHealthFixBackupLocation:
    def test_apply_fixes_backup_is_hidden_and_single_slot(self, tmp_path):
        from health_checker import apply_fixes

        path = tmp_path / "Show.S01E01.en.srt"
        path.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nA\n\n2\n00:00:01,000 --> 00:00:02,000\nA\n\n",
            encoding="utf-8",
        )
        apply_fixes(str(path), ["duplicate_lines"])

        hidden = tmp_path / ".sublarr" / "backups" / "Show.S01E01.en.bak.srt"
        assert hidden.exists()
        assert _sibling_baks(tmp_path) == []
        first = hidden.read_text(encoding="utf-8")

        apply_fixes(str(path), ["duplicate_lines"])
        assert hidden.read_text(encoding="utf-8") == first, "the original must survive"
