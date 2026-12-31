"""Requeues, quarantines, sign-cue cleaning and repairs record action-log rows (package C)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from tests.test_repair_runner import ORIGINAL, candidate, damaged_file  # noqa: F401
from tests.test_srt_sign_cues import SIGNS, _clean, _sidecar, _with_signs, library  # noqa: F401


def _rows():
    from db.models.activity import ActivityLog
    from extensions import db

    return db.session.query(ActivityLog).order_by(ActivityLog.id).all()


@pytest.fixture
def media(library):  # noqa: F811
    folder = library / "Frieren" / "Season 01"
    folder.mkdir(parents=True)
    return folder


def _files(folder, *names):
    out = []
    for name in names:
        p = folder / name
        p.write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n")
        out.append(str(p))
    return out


def test_trash_batch_with_log_action_writes_one_row(media):
    from services.sidecar_trash import trash_batch

    paths = _files(media, "Frieren - S01E02.de.srt", "Frieren - S01E02.de.ass")
    moved = trash_batch(paths, log_action="requeued", summary_key="sparse_requeued")
    assert moved == paths
    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert (row.action, row.summary_key) == ("requeued", "sparse_requeued")
    assert json.loads(row.params_json) == {"count": 2}
    assert row.undo_kind == "trash_batch"
    assert row.undo_ref == json.loads(row.details_json)["batch_id"]
    assert row.subject_title == "Frieren"


def test_trash_batch_without_log_action_stays_silent(media):
    from services.sidecar_trash import trash_batch

    trash_batch(_files(media, "Frieren - S01E02.de.srt"))
    assert _rows() == []


@pytest.mark.parametrize(
    ("module", "summary_key"),
    [
        ("services.sparse_sidecar_audit", "sparse_requeued"),
        ("services.language_agreement_audit", "language_mismatch_requeued"),
        ("services.duplicate_dialogue_audit", "duplicate_dialogue_requeued"),
        ("services.upgrade_sidecars", "upgrade_quarantined"),
    ],
)
def test_every_trash_batch_caller_asks_for_a_row(module, summary_key):
    import importlib
    import inspect

    source = inspect.getsource(importlib.import_module(module))
    assert f'summary_key="{summary_key}"' in source


def test_suspect_quarantine_records_one_row_with_its_batch(media):
    from services.suspect_sidecars import _trash
    from utils.file_revision import file_sha256

    paths = _files(media, "Frieren - S01E02.de.srt")
    digests = {path: file_sha256(path) for path in paths}
    assert _trash(paths, notify=False, expected_sha256=digests) == paths
    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [("trashed", "suspect_quarantined")]
    assert rows[0].undo_kind == "trash_batch"
    assert rows[0].language == "de"


def test_sign_cue_clean_records_signs_cleaned_with_the_bak(library):  # noqa: F811
    path = _sidecar(library, _with_signs(SIGNS))
    assert _clean(path) == "cleaned"
    rows = _rows()
    assert [(r.action, r.summary_key) for r in rows] == [("signs_cleaned", "sign_cues_removed")]
    assert json.loads(rows[0].params_json) == {"count": 2}
    assert rows[0].undo_kind == "sub_bak"
    assert rows[0].undo_ref.endswith("Show - S01E06.de.bak.srt")


def test_repair_records_repaired(app_ctx, candidate, damaged_file):  # noqa: F811
    from services.repair.runner import repair_one

    with (
        patch("services.repair.runner.fetch_original", return_value=ORIGINAL),
        patch("services.repair.runner._record_repair"),
    ):
        assert repair_one(candidate).status == "repaired"
    rows = _rows()
    assert [r.action for r in rows] == ["repaired"]
    assert rows[0].file_path == str(damaged_file)
    assert rows[0].language == "de"
    # package E: a repair keeps the damaged file as a version, so it can be undone
    assert rows[0].undo_kind == "sub_bak"
