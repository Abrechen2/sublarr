"""Language profile database operations -- delegating to SQLAlchemy repository."""

from db.repositories.profiles import ProfileRepository

_repo = None


def _get_repo():
    global _repo
    if _repo is None:
        _repo = ProfileRepository()
    return _repo


# ---- Profile CRUD ----


def create_language_profile(
    name: str,
    source_lang: str,
    source_name: str,
    target_langs: list,
    target_names: list,
    translation_backend: str = "ollama",
    fallback_chain: list = None,
    forced_preference: str = "disabled",
    hi_preference: str = "include",
    forced_scoring: str = "include",
    prefer_signs: bool | int = 0,
    download_full: bool | int = 1,
    must_contain: list = None,
    must_not_contain: list = None,
    cutoff_language: str = "",
    audio_exclude_languages: list = None,
    mt_keep_seeking_original: bool | int = 0,
    mt_on_original_found: str = "notify",
    mt_min_original_score: int = 1,
    mt_min_original_quality: int = 0,
    combine_enabled: bool | int = 0,
    combine_format: str = "ass",
    combine_languages: list = None,
    combine_position: dict = None,
    enabled_providers: list = None,
    scoring_preset: str = "",
) -> int:
    """Create a new language profile. Returns the profile ID."""
    return _get_repo().create_profile(
        name,
        source_lang,
        source_name,
        target_langs,
        target_names,
        translation_backend,
        fallback_chain,
        forced_preference,
        hi_preference=hi_preference,
        forced_scoring=forced_scoring,
        prefer_signs=prefer_signs,
        download_full=download_full,
        must_contain=must_contain,
        must_not_contain=must_not_contain,
        cutoff_language=cutoff_language,
        audio_exclude_languages=audio_exclude_languages,
        mt_keep_seeking_original=mt_keep_seeking_original,
        mt_on_original_found=mt_on_original_found,
        mt_min_original_score=mt_min_original_score,
        mt_min_original_quality=mt_min_original_quality,
        combine_enabled=combine_enabled,
        combine_format=combine_format,
        combine_languages=combine_languages,
        combine_position=combine_position,
        enabled_providers=enabled_providers,
        scoring_preset=scoring_preset,
    )


def get_language_profile(profile_id: int) -> dict | None:
    """Get a language profile by ID."""
    return _get_repo().get_profile(profile_id)


def get_all_language_profiles() -> list:
    """Get all language profiles, default first."""
    return _get_repo().get_profiles()


def update_language_profile(profile_id: int, **fields):
    """Update a language profile's fields."""
    return _get_repo().update_profile(profile_id, **fields)


def delete_language_profile(profile_id: int) -> bool:
    """Delete a language profile (cannot delete default). Returns True if deleted."""
    return _get_repo().delete_profile(profile_id)


def set_profile_as_default_for_all(profile_id: int) -> bool:
    """Set profile as global default and clear all explicit series/movie assignments."""
    return _get_repo().set_as_default_for_all(profile_id)


def get_default_profile() -> dict:
    """Get the default language profile."""
    return _get_repo().get_default_profile()


# ---- Series profile assignments ----


def get_series_profile(sonarr_series_id: int, instance_name: str | None = None) -> dict:
    """Get the language profile assigned to a series. Falls back to default.

    ``instance_name`` is the Sonarr instance the id belongs to (None: the default one).
    """
    return _get_repo().get_series_profile(sonarr_series_id, instance_name)


def get_movie_profile(radarr_movie_id: int, instance_name: str | None = None) -> dict:
    """Get the language profile assigned to a movie. Falls back to default.

    ``instance_name`` is the Radarr instance the id belongs to (None: the default one).
    """
    return _get_repo().get_movie_profile(radarr_movie_id, instance_name)


def get_profile_for_item(item: dict | None) -> dict:
    """The profile governing a wanted item / arr_context: series, movie, default.

    Standalone titles are looked up under their owner key (the negated id,
    services/media_ids.py), so a standalone series never reads the
    assignment of the Sonarr series that shares its number. Falls back to the
    default profile like ``get_series_profile`` / ``get_movie_profile``.
    """
    from services.media_ids import movie_key_for_item, series_key_for_item

    instance_name = (item or {}).get("instance_name") or None
    series_key = series_key_for_item(item)
    if series_key is not None:
        return get_series_profile(series_key, instance_name)
    movie_key = movie_key_for_item(item)
    if movie_key is not None:
        return get_movie_profile(movie_key, instance_name)
    return get_default_profile()


def assign_series_profile(sonarr_series_id: int, profile_id: int, instance_name: str | None = None):
    """Assign a language profile to a series of ``instance_name`` (None: the default one)."""
    return _get_repo().set_series_profile(sonarr_series_id, profile_id, instance_name)


def assign_movie_profile(radarr_movie_id: int, profile_id: int, instance_name: str | None = None):
    """Assign a language profile to a movie of ``instance_name`` (None: the default one)."""
    return _get_repo().set_movie_profile(radarr_movie_id, profile_id, instance_name)


def get_series_profile_assignments(instance_name: str | None = None) -> dict:
    """Get the series -> profile_id assignments of one instance (None: the default one)."""
    result = _get_repo().get_profile_assignments(instance_name)
    return result.get("series", {})


def get_movie_profile_assignments(instance_name: str | None = None) -> dict:
    """Get the movie -> profile_id assignments of one instance (None: the default one)."""
    result = _get_repo().get_profile_assignments(instance_name)
    return result.get("movies", {})


def get_series_profile_map(instance_name: str | None = None) -> dict:
    """Get the series -> {profile_id, profile_name} map of one instance for library enrichment."""
    return _get_repo().get_series_profile_map(instance_name)


def get_series_missing_counts() -> dict:
    """Get wanted item counts per series: {series_id: count}."""
    return _get_repo().get_series_missing_counts()


# Keep private helper for backward compat
def _row_to_profile(row) -> dict:
    """Convert a database row to a profile dict (legacy compat)."""
    if hasattr(row, "__dict__"):
        return _get_repo()._row_to_profile(row)
    return dict(row) if row else None
