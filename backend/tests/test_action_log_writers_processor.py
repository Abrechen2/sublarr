"""The subtitle processor records one action-log row per file it changed (package C)."""

from __future__ import annotations

import json

SRT = (
    "1\n00:00:01,000 --> 00:00:03,000\n[MUSIC PLAYING]\n\n"
    "2\n00:00:04,000 --> 00:00:06,000\n(sighs) Hello there\n\n"
    "3\n00:00:07,000 --> 00:00:09,000\nGoodbye World\n"
)


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


def _sub(tmp_path, text=SRT):
    folder = tmp_path / "Frieren" / "Season 01"
    folder.mkdir(parents=True)
    path = folder / "Frieren - S01E02.en.srt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_hi_removal_records_one_row_with_the_bak(app_ctx, tmp_path):
    from subtitle_filename import find_existing_bak
    from subtitle_processor import ModConfig, ModName, apply_mods

    path = _sub(tmp_path)
    result = apply_mods(path, [ModConfig(mod=ModName.HI_REMOVAL)], trigger="automation")
    assert result.changes

    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "hi_removed"
    assert row.summary_key == "hi_removed_n"
    assert row.triggered_by == "automation"
    assert row.language == "en"
    assert row.subject_title == "Frieren"
    assert row.undo_kind == "sub_bak"
    assert row.undo_ref == find_existing_bak(path)
    assert json.loads(row.params_json)["count"] == len(result.changes)


def test_dry_run_and_no_change_record_nothing(app_ctx, tmp_path):
    from subtitle_processor import ModConfig, ModName, apply_mods

    path = _sub(tmp_path, "1\n00:00:01,000 --> 00:00:03,000\nPlain line\n")
    apply_mods(path, [ModConfig(mod=ModName.HI_REMOVAL)], dry_run=True)
    apply_mods(path, [ModConfig(mod=ModName.HI_REMOVAL)])
    assert _rows() == []


def test_several_mods_share_one_row(app_ctx, tmp_path):
    from subtitle_processor import ModConfig, ModName, apply_mods

    path = _sub(tmp_path, SRT + "\n4\n00:00:10,000 --> 00:00:12,000\nSubtitles by SomeGroup\n")
    apply_mods(
        path,
        [ModConfig(mod=ModName.HI_REMOVAL), ModConfig(mod=ModName.CREDIT_REMOVAL)],
    )
    rows = _rows()
    assert len(rows) == 1
    by_mod = json.loads(rows[0].params_json)["by_mod"]
    if len(by_mod) > 1:
        assert rows[0].summary_key == "subtitle_processed"
    assert rows[0].action == "hi_removed"
