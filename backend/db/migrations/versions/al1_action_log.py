"""activity_log becomes the central action log (docs/ACTION_LOG.md).

Adds the fine-grained ``action``, the trigger, the subject (ids + title),
language, i18n summary and the undo reference, plus three indexes. Every new
column is nullable without a server default, so on PostgreSQL each ADD COLUMN
is a catalog-only change that does not rewrite the table. The backfill reads
and updates ``action``/``summary_key``/``language`` in id-ordered batches.

The legacy mapping below is a frozen copy of
``services.action_log.action_from_legacy``: a migration must not change when
app code does. ``tests/test_action_log.py`` checks the two still agree.

Revision ID: al1_action_log
Revises: inst3_health_instance
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "al1_action_log"
down_revision = "inst3_health_instance"
branch_labels = None
depends_on = None

_TABLE = "activity_log"
_BATCH = 1000

COLUMNS: list[tuple[str, sa.types.TypeEngine]] = [
    ("action", sa.String(40)),
    ("triggered_by", sa.String(16)),
    ("job_id", sa.String(64)),
    ("job_run_id", sa.Integer()),
    ("series_id", sa.Integer()),
    ("movie_id", sa.Integer()),
    ("episode_id", sa.Integer()),
    ("standalone_series_id", sa.Integer()),
    ("standalone_movie_id", sa.Integer()),
    ("instance_name", sa.String(100)),
    ("subject_title", sa.Text()),
    ("language", sa.String(16)),
    ("summary_key", sa.String(64)),
    ("params_json", sa.Text()),
    ("undo_kind", sa.String(20)),
    ("undo_ref", sa.Text()),
    ("undo_expires_at", sa.DateTime(timezone=True)),
    ("undone_at", sa.DateTime(timezone=True)),
]

INDEXES: list[tuple[str, list[str]]] = [
    ("ix_activity_log_created_at", ["created_at"]),
    ("ix_activity_log_action_created", ["action", "created_at"]),
    ("ix_activity_log_series", ["series_id"]),
]

_LEGACY_DETAIL_ACTIONS = {"stream_sweep": "stream_swept", "audio_cleanup": "audio_cleaned"}
_LEGACY_EVENT_ACTIONS = {
    "download": "downloaded",
    "translate": "translated",
    "extract": "extracted",
    "delete": "trashed",
    "scan": "scanned",
    "search": "searched",
}


def legacy_action(event_type: str, status: str | None, details: dict | None) -> str:
    """The action an old-style (event_type, status, details) row stands for."""
    detail_action = (details or {}).get("action") if isinstance(details, dict) else None
    if detail_action in _LEGACY_DETAIL_ACTIONS:
        return _LEGACY_DETAIL_ACTIONS[detail_action]
    if event_type == "download" and status == "rollback":
        return "rolled_back"
    return _LEGACY_EVENT_ACTIONS.get(event_type, "other")


def _language(details) -> str | None:
    if not isinstance(details, dict):
        return None
    lang = details.get("language")
    return str(lang)[:16] if lang else None


def backfill_actions(conn, batch_size: int = _BATCH) -> int:
    """Fill ``action``, ``summary_key`` and ``language`` where ``action`` is NULL.

    Walks the table by id in batches so a large log never needs one huge
    UPDATE statement. Returns the number of rows filled.
    """
    total = 0
    last_id = 0
    select = sa.text(  # sql-identifiers-only
        f"SELECT id, event_type, status, details_json FROM {_TABLE} "
        "WHERE action IS NULL AND id > :last ORDER BY id LIMIT :n"
    )
    while True:
        rows = conn.execute(select, {"last": last_id, "n": batch_size}).fetchall()
        if not rows:
            return total
        # One UPDATE per distinct (action, language) in the batch rather than
        # one per row: a batch holds a handful of pairs, so 120k rows on
        # PostgreSQL take a few hundred statements instead of 120k.
        by_value: dict[tuple[str, str | None], list[int]] = {}
        for row_id, event_type, status, details_json in rows:
            try:
                details = json.loads(details_json) if details_json else None
            except (TypeError, ValueError):
                details = None  # unreadable details: the event_type still decides
            key = (legacy_action(event_type, status, details), _language(details))
            by_value.setdefault(key, []).append(row_id)
        for (action, language), ids in by_value.items():
            conn.execute(
                sa.text(  # sql-identifiers-only
                    f"UPDATE {_TABLE} SET action = :action, summary_key = :action, "
                    "language = COALESCE(language, :language) WHERE id IN :ids"
                ).bindparams(sa.bindparam("ids", expanding=True)),
                {"action": action, "language": language, "ids": ids},
            )
        total += len(rows)
        last_id = rows[-1][0]


def ensure_indexes(conn) -> None:
    """Create the action-log indexes that are missing (both dialects)."""
    for name, cols in INDEXES:
        conn.execute(
            sa.text(  # sql-identifiers-only
                f"CREATE INDEX IF NOT EXISTS {name} ON {_TABLE} ({', '.join(cols)})"
            )
        )


def untracked_repair(conn) -> int:
    """Untracked DBs: the columns come from the model; add indexes and backfill."""
    if not sa.inspect(conn).has_table(_TABLE):
        return 0
    ensure_indexes(conn)
    return backfill_actions(conn)


def _present_columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def _present_indexes() -> set[str]:
    return {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(_TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(_TABLE):
        return
    present = _present_columns()
    missing = [(name, type_) for name, type_ in COLUMNS if name not in present]
    if missing:
        with op.batch_alter_table(_TABLE) as batch:
            for name, type_ in missing:
                batch.add_column(sa.Column(name, type_, nullable=True))
    indexes = _present_indexes()
    for name, cols in INDEXES:
        if name not in indexes:
            op.create_index(name, _TABLE, cols)
    backfill_actions(bind)


def downgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table(_TABLE):
        return
    indexes = _present_indexes()
    for name, _cols in INDEXES:
        if name in indexes:
            op.drop_index(name, table_name=_TABLE)
    present = _present_columns()
    drop = [name for name, _type in COLUMNS if name in present]
    if drop:
        with op.batch_alter_table(_TABLE) as batch:
            for name in drop:
                batch.drop_column(name)
