"""Which sidecar belongs to which video and language, and which may be replaced."""

import os
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.sidecar_samples import ass, save_download, srt


@pytest.fixture
def media(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path))
    return tmp_path


def _video(media, name="Film"):
    video = media / f"{name}.mkv"
    video.write_bytes(b"video")
    return video


# ── Names ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "stem", ["Show.S01E01.1080p.WEB", "Film.2019.DVD", "Film.The.End", "Film.It", "Show.S01E01-GRP"]
)
def test_hindi_sidecar_is_found_whatever_the_video_name_ends_in(media, stem):
    from providers.download_manager import _video_for_sidecar
    from translator import detect_existing_target_for_lang

    video = _video(media, stem)
    sidecar = media / f"{stem}.hi.srt"
    sidecar.write_text(srt(3))
    assert detect_existing_target_for_lang(str(video), "hi") == "srt"
    assert _video_for_sidecar(str(sidecar)) == str(video)


@pytest.mark.parametrize("tag", ["en.hi", "ger.hi", "pt-br.hi", "lat.hi", "en.forced.hi"])
def test_hi_after_a_language_stays_hearing_impaired(tag):
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(f"/m/Show.{tag}.srt")
    assert parsed.base == "Show"
    assert "hi" in parsed.modifiers


def test_hindi_wanted_item_is_closed_by_its_own_download(media):
    from config import get_settings
    from wanted_search import process

    video = _video(media, "Show.S01E01.1080p.WEB")
    save_download(media / "Show.S01E01.1080p.WEB.hi.srt", srt(40))
    with (
        patch.object(get_settings(), "upgrade_enabled", False),
        patch.object(process, "update_existing_sub"),
        patch.object(process, "update_wanted_status"),
    ):
        outcome = process._check_existing_sidecar(
            {"file_path": str(video), "subtitle_type": "full"}, 1, "hi", get_settings()
        )
    assert outcome["status"] == "skipped"


def test_hindi_sidecar_of_a_video_ending_in_a_language_code_is_no_orphan(media):
    from dedup_engine import scan_orphaned_subtitles

    _video(media, "Film.It")
    (media / "Film.It.hi.srt").write_text(srt(3))
    (media / "Gone.de.srt").write_text(srt(3))
    assert [o["filename"] for o in scan_orphaned_subtitles(str(media))] == ["Gone.de.srt"]


# ── Regional and script variants ─────────────────────────────────────────────


def _upgrade_to_ass(video, language):
    from config import get_settings
    from providers.base import SubtitleFormat, SubtitleResult
    from wanted_search import process

    result = SubtitleResult(
        provider_name="os",
        subtitle_id="9",
        language=language,
        format=SubtitleFormat.ASS,
        filename="x.ass",
    )
    result.content, result.score = ass(40).encode(), 300
    saved = video.with_suffix(f".{language}.ass")

    def save(found, path, **_):
        saved.write_bytes(found.content)
        return str(saved)

    process._try_target_ass_direct(
        {
            "item": {"id": 1, "file_path": str(video)},
            "item_id": 1,
            "item_lang": language,
            "settings": get_settings(),
            "manager": SimpleNamespace(
                search_and_download_best=lambda *a, **k: result, save_subtitle=save
            ),
            "query": None,
            "_pf": {"must_contain": [], "must_not_contain": []},
            "file_path": str(video),
            "is_upgrade": True,
            "current_score": 50,
        }
    )
    assert saved.exists()


def _old_srt(path):
    path.write_text(srt(40))
    os.utime(path, (time.time() - 90 * 86400,) * 2)
    return path


@pytest.mark.parametrize("language, variant", [("zh", "zh-hant"), ("es", "es-419")])
def test_upgrade_keeps_a_regional_track(media, language, variant):
    from translator import detect_existing_target_for_lang

    video = _video(media)
    regional = _old_srt(media / f"Film.{variant}.srt")
    assert detect_existing_target_for_lang(str(video), language) == "srt"
    _upgrade_to_ass(video, language)
    assert regional.exists()


@pytest.mark.parametrize("language, alias", [("de", "ger"), ("es", "spa")])
def test_upgrade_retires_another_spelling_of_the_language(media, language, alias):
    video = _video(media)
    same = _old_srt(media / f"Film.{alias}.srt")
    _upgrade_to_ass(video, language)
    assert not same.exists()


@pytest.mark.parametrize("language, other", [("zh-hans", "zh"), ("zh-hant", "zh")])
def test_retranslation_leaves_the_generic_track_in_place(media, language, other):
    from services.retranslation_targets import RetranslationTargets

    video = _video(media)
    generic = media / f"Film.{other}.srt"
    generic.write_text(srt(3))
    assert str(generic) not in RetranslationTargets(str(video), language).paths


# ── Sublarr's own files on a video upgrade ───────────────────────────────────


def _put_aside(video):
    from services.upgrade_sidecars import quarantine_for_upgrade

    with patch("services.suspect_sidecars.requeue_videos"):
        return quarantine_for_upgrade(str(video))


@pytest.fixture
def downloaded(media):
    from db.providers import record_subtitle_download

    video = _video(media)
    sidecar = media / "Film.de.srt"
    save_download(sidecar, srt(40))
    record_subtitle_download("os", "9", "de", "srt", str(video), 90)
    return video, sidecar


def _sync(sidecar):
    from services.foreign_tracks.sidecars import carry_origin_after_rewrite, vouch_before_rewrite

    vouch = vouch_before_rewrite(str(sidecar))
    assert vouch
    sidecar.write_text(srt(40, "verschoben"))
    carry_origin_after_rewrite(vouch)


def _translate(video, sidecar):
    from db.providers import record_subtitle_download

    sidecar.write_text(srt(40, "Erde"))
    record_subtitle_download(
        "translation", "", "de", "srt", str(video), 0, source="machine_translation"
    )


def _edit_later(sidecar):
    sidecar.write_text(srt(40, "von Hand"))
    later = time.time() + 3600
    os.utime(sidecar, (later, later))


def test_synced_download_is_put_aside(downloaded):
    video, sidecar = downloaded
    _sync(sidecar)
    assert _put_aside(video) == 1


def test_translation_that_replaced_a_download_is_put_aside(downloaded):
    video, sidecar = downloaded
    _translate(video, sidecar)
    assert _put_aside(video) == 1


@pytest.mark.parametrize("before", ["download", "sync", "translation"])
def test_file_changed_by_somebody_else_is_kept(downloaded, before):
    video, sidecar = downloaded
    if before == "sync":
        _sync(sidecar)
    elif before == "translation":
        _translate(video, sidecar)
    _edit_later(sidecar)
    assert _put_aside(video) == 0
    assert sidecar.exists()


def test_quick_edit_of_a_download_is_kept(downloaded):
    """Right after the download the time alone cannot tell an edit apart."""
    video, sidecar = downloaded
    sidecar.write_text(srt(40, "von Hand"))
    assert _put_aside(video) == 0


# ── Manual upload ────────────────────────────────────────────────────────────

VTT = b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHallo\n"


def _upload(video, media):
    from services.subtitle_upload import save_manual_subtitle

    return save_manual_subtitle(str(video), VTT, "vtt", "de", None, True, [str(media)])


def _replaced_files(media):
    files = [media / "Film.de.srt", media / "Film.ger.ass"]
    files[0].write_text(srt(40))
    files[1].write_text(ass(40))
    return files


def test_upload_replaces_every_spelling_and_can_be_undone(media):
    from db.models.activity import ActivityLog
    from extensions import db
    from services.sidecar_trash import restore_batch

    video = _video(media)
    old = _replaced_files(media)
    uploaded = _upload(video, media)
    assert not any(path.exists() for path in old)
    row = db.session.query(ActivityLog).filter_by(summary_key="upload_replaced").one()
    assert row.undo_kind == "trash_batch"
    os.remove(uploaded)
    assert not restore_batch(str(media), row.undo_ref)["failed"]
    assert all(path.exists() for path in old)


def test_upload_restores_everything_when_one_file_cannot_be_trashed(media):
    from services.subtitle_upload import UploadError
    from services.trash_actions import TrashBatch

    video = _video(media)
    old = _replaced_files(media)
    move = TrashBatch.move

    def refuse_second(batch, path):
        return "no space" if batch.entries else move(batch, path)

    with patch.object(TrashBatch, "move", refuse_second), pytest.raises(UploadError) as error:
        _upload(video, media)
    assert error.value.status == 409
    assert all(path.exists() for path in old)
    assert not (media / "Film.de.vtt").exists()


# ── Several findings in one file ─────────────────────────────────────────────


@pytest.fixture
def two_findings(media):
    """A cp1252 file with an escape leak: two findings recorded by the same scan."""
    from db.models.core import SubtitleHealthFinding
    from extensions import db
    from services.subtitle_health.raw_io import md5_bytes

    sidecar = media / "Film.de.srt"
    text = srt(40).replace("Hallo Welt 3\n", "{\\an8}Hallo\\hWelt 3\n").replace("Welt 7", "für 7")
    sidecar.write_bytes(text.encode("cp1252"))
    rows = [
        SubtitleHealthFinding(
            episode_id=5,
            instance_name="",
            target_kind="sidecar",
            target_path=str(sidecar),
            lang="de",
            issue_type=issue,
            severity="confirmed",
            raw_hash=md5_bytes(sidecar.read_bytes()),
            status="open",
            detected_at=datetime.now(UTC),
        )
        for issue in ("encoding_mojibake", "ass_escape_leak")
    ]
    db.session.add_all(rows)
    db.session.commit()
    return sidecar, [row.id for row in rows]


def test_second_finding_of_a_scan_can_be_fixed_too(two_findings):
    from services.subtitle_health.apply import apply_fix

    _, (first, second) = two_findings
    assert apply_fix(first, "reencode")["changed"]
    assert apply_fix(second, "repair_escapes")["changed"]


def test_second_finding_is_refused_after_a_foreign_change(two_findings):
    from services.subtitle_health.apply import apply_fix

    sidecar, (first, second) = two_findings
    assert apply_fix(first, "reencode")["changed"]
    sidecar.write_bytes(sidecar.read_bytes() + b"\n")
    assert apply_fix(second, "repair_escapes") == {
        "changed": False,
        "reason": "subtitle changed since the scan",
    }


def test_finding_is_not_refreshed_when_the_file_changed_right_after_the_fix(two_findings):
    from services.subtitle_health import store
    from services.subtitle_health.apply import apply_fix

    sidecar, (first, second) = two_findings
    before = store.get_finding(second)["raw_hash"]
    record = store.record_fix

    def change_after_fix(**kwargs):
        fix_id = record(**kwargs)
        sidecar.write_bytes(b"somebody else")
        return fix_id

    with patch.object(store, "record_fix", side_effect=change_after_fix):
        apply_fix(first, "reencode")
    assert store.get_finding(second)["raw_hash"] == before
