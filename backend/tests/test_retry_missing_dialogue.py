from datetime import UTC, datetime, timedelta

import sqlalchemy as sa

from db.migrations.versions.ts1_retry_missing_dialogue import _recover


def test_recovery_is_scoped_and_repeat_safe():
    now = datetime(2026, 12, 25, tzinfo=UTC)
    old = now + timedelta(days=30)
    failure = "No dialog lines found to translate"
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("""CREATE TABLE wanted_items (id INTEGER PRIMARY KEY, status TEXT, file_path TEXT,
        target_language TEXT, subtitle_type TEXT, failure_kind TEXT, error TEXT,
        last_search_at DATETIME, last_error_at DATETIME, retry_after DATETIME,
        sonarr_episode_id INTEGER, radarr_movie_id INTEGER, standalone_series_id INTEGER, standalone_movie_id INTEGER)""")
        conn.exec_driver_sql("""CREATE TABLE subtitle_automation_queue (wanted_item_id INTEGER,file_path TEXT,
        target_language TEXT,task_type TEXT,state TEXT,last_error TEXT,last_finished_at DATETIME,next_retry_at DATETIME)""")
        for i in range(1, 9):
            conn.exec_driver_sql(
                "INSERT INTO wanted_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    "found" if i == 2 else "wanted",
                    "ep",
                    "de",
                    "forced" if i == 3 else "full",
                    "translation_error",
                    failure,
                    now if i == 4 else None,
                    now,
                    old,
                    None if i == 5 else 3,
                    None,
                    None,
                    None,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO subtitle_automation_queue VALUES(?,?,?,?,?,?,?,NULL)",
                (
                    i,
                    "ep",
                    "fr" if i == 6 else "de",
                    "sidecar_translate",
                    "done" if i == 7 else "failed",
                    failure,
                    now + timedelta(minutes=2 if i == 8 else 0),
                ),
            )

        def dates():
            return [
                datetime.fromisoformat(r[0])
                for r in conn.exec_driver_sql("SELECT retry_after FROM wanted_items ORDER BY id")
            ]

        assert _recover(conn, now) == 1
        after = dates()
        assert now <= after[0] < now + timedelta(hours=12)
        assert after[1:] == [old] * 7
        assert _recover(conn, now + timedelta(hours=1)) == 0
        assert dates() == after
