"""Wanted items database operations -- delegating to SQLAlchemy repository."""

from db.repositories.wanted import WantedRepository

_repo = None


def _get_repo():
    global _repo
    if _repo is None:
        _repo = WantedRepository()
    return _repo


def batch_upsert_context():
    """Context manager that batches all upsert_wanted_item calls into one DB commit.

    Thread-safe: uses thread-local batch mode so only the calling thread is
    affected. Use in background scanners to reduce per-item commits to one
    commit per batch (e.g. one commit per series instead of one per episode).

    Usage::

        with batch_upsert_context():
            upsert_wanted_item(...)   # deferred
            upsert_wanted_item(...)   # deferred
        # single commit here
    """
    return _get_repo().batch()


def upsert_wanted_item(
    item_type: str,
    file_path: str,
    title: str = "",
    season_episode: str = "",
    existing_sub: str = "",
    missing_languages: list = None,
    sonarr_series_id: int = None,
    sonarr_episode_id: int = None,
    radarr_movie_id: int = None,
    standalone_series_id: int = None,
    standalone_movie_id: int = None,
    upgrade_candidate: bool = False,
    current_score: int = 0,
    target_language: str = "",
    instance_name: str = "",
    subtitle_type: str = "full",
    embedded_languages: list = None,
    *,
    status: str = "wanted",
    probe_state: str | None = None,
    probe_reason: str = "",
) -> tuple:
    """Insert or update a wanted item. Returns (row_id, was_updated).

    ``status`` is keyword-only: every other argument is forwarded positionally
    below, so a new positional parameter would shift them all.
    """
    return _get_repo().upsert_wanted_item(
        item_type,
        file_path,
        title,
        season_episode,
        existing_sub,
        missing_languages,
        sonarr_series_id,
        sonarr_episode_id,
        radarr_movie_id,
        standalone_series_id,
        standalone_movie_id,
        upgrade_candidate,
        current_score,
        target_language,
        instance_name,
        subtitle_type,
        embedded_languages,
        status=status,
        probe_state=probe_state,
        probe_reason=probe_reason,
    )


def get_wanted_items(
    page: int = 1,
    per_page: int = 50,
    item_type: str = None,
    status: str = None,
    series_id: int = None,
    movie_id: int = None,
    subtitle_type: str = None,
    sort_by: str = "added_at",
    sort_dir: str = "desc",
    search: str = None,
    *,
    standalone_series: bool = False,
    probe_state: str = None,
    instance_name: str | None = None,
    radarr_movie_id: int | None = None,
    movie_instance_name: str | None = None,
) -> dict:
    """Get paginated wanted items with optional filters, sorting, and text search.

    ``standalone_series`` makes ``series_id`` match ``standalone_series_id``;
    ``movie_id`` is a standalone movie, ``radarr_movie_id`` a Radarr one of
    ``movie_instance_name``.
    """
    return _get_repo().get_wanted_items(
        page,
        per_page,
        item_type,
        status,
        series_id,
        movie_id,
        subtitle_type,
        sort_by=sort_by,
        sort_dir=sort_dir,
        search=search,
        standalone_series=standalone_series,
        probe_state=probe_state,
        instance_name=instance_name,
        radarr_movie_id=radarr_movie_id,
        movie_instance_name=movie_instance_name,
    )


def get_items_for_scheduled_search(
    limit: int,
    order: str = "fair",
    priority_weighting: bool | None = None,
) -> list[dict]:
    """Return wanted items eligible for scheduler-driven search, ordered by preset.

    See ``WantedRepository.get_items_for_scheduled_search`` for full contract.
    When ``priority_weighting`` is ``None`` the repo reads the settings flag.
    """
    return _get_repo().get_items_for_scheduled_search(limit, order, priority_weighting)


def get_wanted_item(item_id: int) -> dict | None:
    """Get a single wanted item by ID."""
    return _get_repo().get_wanted_item(item_id)


def get_wanted_item_by_path(file_path: str) -> dict | None:
    """Get a wanted item by file path."""
    return _get_repo().get_wanted_by_file_path(file_path)


def get_wanted_items_by_path(file_path: str) -> list[dict]:
    """Get all wanted items sharing a file path (one per target language)."""
    return _get_repo().get_wanted_items_by_path(file_path)


def get_wanted_ids_of_kind(file_paths: list[str], subtitle_type: str) -> list[tuple]:
    """(id, file_path, target_language) of the full or forced rows of these files."""
    return _get_repo().get_wanted_ids_of_kind(file_paths, subtitle_type)


def get_pending_ids_by_language(file_paths: list[str]) -> list[tuple]:
    """(id, file_path, target_language) of the still-waiting rows of these files."""
    return _get_repo().get_pending_ids_by_language(file_paths)


def update_wanted_status(item_id: int, status: str, error: str = ""):
    """Update a wanted item's status."""
    return _get_repo().update_wanted_status(item_id, status, error)


def update_wanted_search_outcome(item_id: int, **fields) -> bool:
    """Partial update for scheduler-driven search outcomes.

    See ``WantedRepository.update_wanted_search_outcome`` for full contract.
    """
    return _get_repo().update_wanted_search_outcome(item_id, **fields)


def update_wanted_search(item_id: int):
    """Increment search_count and set last_search_at."""
    return _get_repo().mark_search_attempted(item_id)


def set_wanted_retry_after(item_id: int, retry_after) -> bool:
    """Set retry_after datetime for adaptive backoff."""
    return _get_repo().set_retry_after(item_id, retry_after)


def update_existing_sub(item_id: int, value: str) -> bool:
    """Update the existing_sub field for a wanted item."""
    return _get_repo().update_existing_sub(item_id, value)


def set_decision_log(item_id: int, payload: str | None) -> bool:
    """Store (or clear) the last search decision-log JSON for a wanted item."""
    return _get_repo().set_decision_log(item_id, payload)


def get_decision_log(item_id: int) -> str | None:
    """Return the raw decision-log JSON for a wanted item, or None."""
    return _get_repo().get_decision_log(item_id)


def set_mt_pinned(item_id: int, pinned: bool) -> bool:
    """Pin/unpin a provisional MT (feature #8b) — see ``WantedRepository.set_mt_pinned``."""
    return _get_repo().set_mt_pinned(item_id, pinned)


def set_mt_pending_original(item_id: int, payload: str | None) -> bool:
    """Record/clear the pending-original signal — see
    ``WantedRepository.set_mt_pending_original``."""
    return _get_repo().set_mt_pending_original(item_id, payload)


def get_mt_pending_items() -> list[dict]:
    """List wanted items with a pending-original notification — see
    ``WantedRepository.get_mt_pending_items``."""
    return _get_repo().get_mt_pending_items()


def delete_wanted_items(file_paths: list):
    """Delete wanted items by file paths (batch)."""
    for fp in file_paths or []:
        _get_repo().delete_wanted_by_file_path(fp)


def delete_wanted_for_arr_item(**kwargs) -> int:
    """Delete the rows of one Sonarr series / episode set or Radarr movie
    within one instance — see ``WantedRepository.delete_wanted_for_arr_item``."""
    return _get_repo().delete_wanted_for_arr_item(**kwargs)


def delete_wanted_item(item_id: int):
    """Delete a single wanted item."""
    return _get_repo().delete_wanted_item(item_id)


def delete_wanted_items_by_ids(item_ids: list):
    """Delete wanted items by their IDs (batch)."""
    return _get_repo().delete_wanted_items_by_ids(item_ids)


def get_wanted_count(status: str = None) -> int:
    """Get count of wanted items with optional status filter."""
    return _get_repo().get_wanted_count(status)


def get_wanted_count_for_instance(instance_name: str) -> int:
    """Rows that belong to one Sonarr/Radarr instance (by ``instance_name``)."""
    return _get_repo().get_wanted_count_for_instance(instance_name)


def get_wanted_summary() -> dict:
    """Get aggregated wanted counts by type, status, and existing_sub."""
    return _get_repo().get_wanted_summary()


def get_all_wanted_file_paths() -> set:
    """Get all file paths currently in the wanted table (for cleanup)."""
    return _get_repo().get_all_wanted_file_paths()


def get_wanted_items_for_cleanup() -> list:
    """Get wanted items with file_path, target_language, instance_name, and id for cleanup."""
    return _get_repo().cleanup_wanted_items()


def get_upgradeable_count() -> int:
    """Get count of items marked as upgrade candidates."""
    return _get_repo().get_upgradeable_count()


def find_wanted_by_episode(
    sonarr_episode_id: int, target_language: str = "", instance_name: str | None = None
) -> dict | None:
    """Find a wanted item for a specific episode + language (of one Sonarr instance)."""
    return _get_repo().find_wanted_by_episode(sonarr_episode_id, target_language, instance_name)


def get_series_missing_counts(instance_name: str | None = None) -> dict:
    """Get count of 'wanted' items per Sonarr series ID.

    Returns:
        Dict mapping sonarr_series_id -> count of wanted items.
    """
    return _get_repo().get_series_missing_counts(instance_name)


def get_series_low_score_counts(
    *, standalone: bool = False, instance_name: str | None = None
) -> dict:
    """Open upgrade candidates per series (Sonarr id, or standalone id)."""
    return _get_repo().get_series_low_score_counts(
        standalone=standalone, instance_name=instance_name
    )


def get_wanted_for_series(
    series_id: int, *, standalone: bool = False, instance_name: str | None = None
) -> list:
    """Get all wanted items for a Sonarr series of one instance (or a standalone one)."""
    return _get_repo().get_wanted_for_series(
        series_id, standalone=standalone, instance_name=instance_name
    )


def get_wanted_for_movie(radarr_movie_id: int, instance_name: str | None = None) -> list:
    """Get all wanted items for a Radarr movie of one instance."""
    return _get_repo().get_wanted_for_movie(radarr_movie_id, instance_name)


def get_wanted_by_subtitle_type() -> dict:
    """Get wanted item counts grouped by subtitle_type."""
    return _get_repo().get_wanted_by_subtitle_type()


def get_wanted_items_by_ids(item_ids: list) -> dict:
    """Fetch multiple wanted items by ID in one query. Returns dict mapping id -> item dict."""
    return _get_repo().get_wanted_items_by_ids(item_ids)


# Keep private helper for backward compat
def _row_to_wanted(row) -> dict:
    """Convert a database row to a wanted item dict (legacy compat)."""
    if hasattr(row, "__dict__"):
        return _get_repo()._row_to_wanted(row)
    return dict(row) if row else None


def set_probe_state_for_path(
    file_path: str, state: str, reason: str = "", *, only_unclassified: bool = False
) -> int:
    """Record a probe-gate state on every wanted row of a file. Returns rows changed."""
    return _get_repo().set_probe_state_for_path(
        file_path, state, reason, only_unclassified=only_unclassified
    )
