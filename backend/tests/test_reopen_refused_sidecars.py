"""Upgrade step: retry sidecar translations refused before every sidecar was tried."""

import sqlalchemy as sa

from db.migrations.versions.rs1_reopen_refused_sidecars import reopen
from db.untracked_data_repairs import REPAIRS

_NO_DIALOG = "No dialog lines found to translate"
_SIGNS = "Source subtitle looks like signs only, not the full dialogue: 24 lines"


def test_only_terminal_dialogue_refusals_of_wanted_full_items_are_reopened():
    #        id, status, type, task, state, error, next_retry
    cases = [
        (1, "wanted", "full", "sidecar_translate", "failed", _NO_DIALOG, None),
        (2, "wanted", "full", "sidecar_translate", "failed", _SIGNS, None),
        (3, "found", "full", "sidecar_translate", "failed", _NO_DIALOG, None),
        (4, "wanted", "forced", "sidecar_translate", "failed", _NO_DIALOG, None),
        (5, "wanted", "full", "embedded_extract", "failed", _NO_DIALOG, None),
        (6, "wanted", "full", "sidecar_translate", "failed", "ollama down", None),
        (7, "wanted", "full", "sidecar_translate", "failed", _NO_DIALOG, "2027-01-01"),
        (8, "wanted", "full", "sidecar_translate", "done", _NO_DIALOG, None),
    ]
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE wanted_items (id INTEGER PRIMARY KEY, status TEXT, subtitle_type TEXT,"
            " file_path TEXT, target_language TEXT)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE subtitle_automation_queue (wanted_item_id INTEGER, file_path TEXT,"
            " target_language TEXT, task_type TEXT, state TEXT, last_error TEXT,"
            " next_retry_at TEXT, attempt_count INTEGER, input_digest TEXT)"
        )
        for i, status, kind, task, state, error, retry in cases:
            conn.exec_driver_sql(
                "INSERT INTO wanted_items VALUES (?,?,?,'ep','de')", (i, status, kind)
            )
            conn.exec_driver_sql(
                "INSERT INTO subtitle_automation_queue VALUES (?,'ep','de',?,?,?,?,3,'abc')",
                (i, task, state, error, retry),
            )

        assert reopen(conn) == 2
        rows = conn.exec_driver_sql(
            "SELECT wanted_item_id, state, attempt_count, input_digest, last_error"
            " FROM subtitle_automation_queue ORDER BY wanted_item_id"
        ).all()
        assert [tuple(r) for r in rows[:2]] == [
            (1, "pending", 0, None, None),
            (2, "pending", 0, None, None),
        ]
        assert all(r[2] == 3 for r in rows[2:])
        assert reopen(conn) == 0


def test_untracked_databases_get_the_step_too():
    assert "rs1_reopen_refused_sidecars" in [revision for revision, _ in REPAIRS]
