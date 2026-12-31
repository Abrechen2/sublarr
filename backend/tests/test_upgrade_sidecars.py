"""Sidecars Sublarr wrote for the old video are put aside on an upgrade (Forgejo #85).

Sonarr deletes only the sidecars it tracks together with the old video. The ones
it does not know stay under the same name and now belong to another release.
With the setting on, an upgrade webhook moves every sidecar Sublarr itself wrote
(a download row or an origin row exists) to the trash and searches again; a
subtitle the user or Sonarr's own import put there is left alone.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.providers import SidecarOrigin
from db.providers import record_subtitle_download
from extensions import db
from services import suspect_sidecars
from services.upgrade_sidecars import quarantine_for_upgrade

SRT = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    suspect_sidecars.invalidate_cache()
    yield tmp_path
    suspect_sidecars.invalidate_cache()


def _video(folder, name="Show - S01E01 WEBDL-1080p"):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    return video


def _downloaded(video, lang, fmt="srt"):
    path = video.with_suffix(f".{lang}.{fmt}")
    path.write_text(SRT)
    record_subtitle_download("opensubtitles", f"id-{lang}", lang, fmt, str(video), 96)
    return path


def _extracted(video, lang):
    path = video.with_suffix(f".{lang}.srt")
    path.write_text(SRT)
    db.session.add(
        SidecarOrigin(
            video_path=str(video), language=lang, origin="extraction", recorded_at=datetime.now(UTC)
        )
    )
    db.session.commit()
    return path


def test_sidecars_sublarr_wrote_are_moved_and_searched_again(library):
    video = _video(library)
    german = _downloaded(video, "de")
    french = _extracted(video, "fr")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 2
    assert not german.exists() and not french.exists()
    (call,) = requeue.call_args_list
    assert sorted(call.args[0]) == [(str(video), "de"), (str(video), "fr")]


def test_a_sidecar_without_provenance_stays(library):
    video = _video(library)
    sonarr_import = video.with_suffix(".en.srt")
    sonarr_import.write_text(SRT)
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert sonarr_import.exists()
    requeue.assert_not_called()


def test_only_this_videos_sidecars_are_touched(library):
    video = _video(library)
    other = _video(library, "Show - S01E02 WEBDL-1080p")
    keep = _downloaded(other, "de")
    _downloaded(video, "de")
    with patch("services.suspect_sidecars.requeue_videos"):
        quarantine_for_upgrade(str(video))
    assert keep.exists()


def test_the_moved_file_is_restorable_from_the_trash(library):
    video = _video(library)
    german = _downloaded(video, "de")
    with patch("services.suspect_sidecars.requeue_videos"):
        quarantine_for_upgrade(str(video))
    trashed = [p for p in library.rglob("*.de.srt") if p != german]
    assert trashed and ".sublarr" in str(trashed[0])


class _Hook:
    """The webhook route with the pipeline and the quarantine replaced."""

    def __init__(self, app_ctx, tmp_path, monkeypatch, enabled):
        from config import get_settings

        settings = get_settings()
        monkeypatch.setattr(settings, "media_path", str(tmp_path), raising=False)
        monkeypatch.setattr(settings, "upgrade_quarantine_sidecars", enabled, raising=False)
        monkeypatch.setattr(settings, "webhook_secret", "s3cret", raising=False)
        self.client = app_ctx.test_client()
        self.video = _video(tmp_path)

    def post(self, kind, upgrade):
        body = {"eventType": "Download", "isUpgrade": upgrade}
        if kind == "sonarr":
            body.update(
                {"series": {"id": 1, "title": "Show"}, "episodeFile": {"path": str(self.video)}}
            )
        else:
            body.update(
                {"movie": {"id": 1, "title": "Film"}, "movieFile": {"path": str(self.video)}}
            )
        with (
            patch("routes.webhooks._spawn_pipeline"),
            patch("routes.webhooks.sonarr._spawn_pipeline", create=True),
            patch("routes.webhooks.radarr._spawn_pipeline", create=True),
            patch("services.upgrade_sidecars.quarantine_for_upgrade") as quarantine,
        ):
            self.response = self.client.post(
                f"/api/v1/webhook/{kind}", json=body, headers={"X-Api-Key": "s3cret"}
            )
        return quarantine


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_the_webhook_quarantines_on_an_upgrade_when_enabled(app_ctx, tmp_path, monkeypatch, kind):
    hook = _Hook(app_ctx, tmp_path, monkeypatch, enabled=True)
    hook.post(kind, upgrade=True).assert_called_once_with(str(hook.video))


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_a_first_import_is_no_upgrade(app_ctx, tmp_path, monkeypatch, kind):
    hook = _Hook(app_ctx, tmp_path, monkeypatch, enabled=True)
    hook.post(kind, upgrade=False).assert_not_called()


@pytest.mark.parametrize("kind", ["sonarr", "radarr"])
def test_the_setting_is_off_by_default(app_ctx, tmp_path, monkeypatch, kind):
    from config_settings import UISettings

    assert UISettings.model_fields["upgrade_quarantine_sidecars"].default is False
    hook = _Hook(app_ctx, tmp_path, monkeypatch, enabled=False)
    hook.post(kind, upgrade=True).assert_not_called()


def test_a_forced_sidecar_the_user_made_stays_next_to_a_downloaded_full_one(library):
    """Provenance is per sidecar: a download row for .en.srt says nothing about .en.forced.srt."""
    video = _video(library)
    full = _downloaded(video, "en")
    forced = video.with_suffix(".en.forced.srt")
    forced.write_text(SRT)
    with patch("services.suspect_sidecars.requeue_videos"):
        quarantine_for_upgrade(str(video))
    assert not full.exists()
    assert forced.exists()


def test_another_format_of_the_language_stays(library):
    video = _video(library)
    srt = _downloaded(video, "en", "srt")
    ass = video.with_suffix(".en.ass")
    ass.write_text("[Script Info]\n")
    with patch("services.suspect_sidecars.requeue_videos"):
        quarantine_for_upgrade(str(video))
    assert not srt.exists()
    assert ass.exists()


def test_a_manual_save_is_the_users_file(library):
    video = _video(library)
    path = video.with_suffix(".de.srt")
    path.write_text(SRT)
    record_subtitle_download("opensubtitles", "id-m", "de", "srt", str(video), 50, source="manual")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert path.exists()
    requeue.assert_not_called()


def test_a_manual_replacement_after_a_download_is_the_users_file(library):
    """Codex review: the older provider row must not outvote the newer manual one."""
    video = _video(library)
    path = _downloaded(video, "en")
    record_subtitle_download("opensubtitles", "id-m2", "en", "srt", str(video), 50, source="manual")
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert path.exists()
    requeue.assert_not_called()


def test_a_download_after_a_manual_save_is_sublarrs_again(library):
    video = _video(library)
    path = video.with_suffix(".en.srt")
    path.write_text(SRT)
    record_subtitle_download("opensubtitles", "id-m3", "en", "srt", str(video), 50, source="manual")
    record_subtitle_download("opensubtitles", "id-p3", "en", "srt", str(video), 90)
    with patch("services.suspect_sidecars.requeue_videos"):
        assert quarantine_for_upgrade(str(video)) == 1
    assert not path.exists()


# --- review 5 #8: a record for the video is not ownership of whatever sits there now ----


def _set_mtime(path, when):
    import os

    os.utime(path, (when.timestamp(), when.timestamp()))


def test_a_sidecar_that_arrived_after_sublarrs_download_stays(library):
    """Sonarr imported a same-named subtitle with the new release, or the user put one
    there: it was written long after the download Sublarr recorded for the old video."""
    from datetime import timedelta

    video = _video(library)
    german = _downloaded(video, "de")
    german.write_text(SRT.replace("Hallo", "Neu"))
    _set_mtime(german, datetime.now(UTC) + timedelta(hours=3))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert german.exists()
    requeue.assert_not_called()


def test_a_sidecar_older_than_sublarrs_record_stays(library):
    """A file unpacked with its release keeps the release's date: not the file the
    download row describes either."""
    from datetime import timedelta

    video = _video(library)
    french = _extracted(video, "fr")
    _set_mtime(french, datetime.now(UTC) - timedelta(days=2))
    with patch("services.suspect_sidecars.requeue_videos"):
        assert quarantine_for_upgrade(str(video)) == 0
    assert french.exists()


def test_a_sidecar_whose_age_cannot_be_read_stays(library):
    video = _video(library)
    german = _downloaded(video, "de")
    with (
        patch("services.upgrade_sidecars._mtime", return_value=None),
        patch("services.suspect_sidecars.requeue_videos"),
    ):
        assert quarantine_for_upgrade(str(video)) == 0
    assert german.exists()


def test_upgrade_skips_edited_subtitle_with_download_timestamp(library):
    import hashlib
    import os

    from db.models.cleanup import SubtitleHash

    video = _video(library)
    sidecar = _downloaded(video, "de")
    before = sidecar.stat()
    db.session.add(
        SubtitleHash(
            file_path=str(sidecar),
            content_hash="x",
            file_size=before.st_size,
            format="srt",
            last_scanned=datetime.now(UTC),
            download_output_sha=hashlib.sha256(sidecar.read_bytes()).hexdigest(),
        )
    )
    db.session.commit()
    sidecar.write_text(SRT.replace("Hallo", "Other"))
    os.utime(sidecar, ns=(before.st_atime_ns, before.st_mtime_ns))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert sidecar.exists()
    requeue.assert_not_called()


def test_upgrade_skips_a_restored_subtitle_even_with_matching_download(library):
    video = _video(library)
    sidecar = _downloaded(video, "de")
    db.session.add(
        SidecarOrigin(
            video_path=str(video), language="de", origin="restored", recorded_at=datetime.now(UTC)
        )
    )
    db.session.commit()
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert quarantine_for_upgrade(str(video)) == 0
    assert sidecar.exists()
    requeue.assert_not_called()
