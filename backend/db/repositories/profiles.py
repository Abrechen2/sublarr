"""Language profiles repository using SQLAlchemy ORM.

Replaces the raw sqlite3 queries in db/profiles.py with SQLAlchemy ORM operations.
Return types match the existing functions exactly. Profile CRUD with cascade to
SeriesLanguageProfile and MovieLanguageProfile.
"""

import json
import logging

from sqlalchemy import delete, func, select

from config import get_settings
from db.models.core import (
    LanguageProfile,
    MovieLanguageProfile,
    SeriesLanguageProfile,
    WantedItem,
)
from db.repositories.base import BaseRepository
from scoring_presets import canonical_preset_name

logger = logging.getLogger(__name__)

VALID_FORCED_PREFERENCES = ("disabled", "separate", "auto")
VALID_HI_PREFERENCES = ("include", "prefer", "exclude", "only")
VALID_FORCED_SCORING = ("include", "prefer", "exclude", "only")
VALID_COMBINE_FORMATS = ("ass", "srt")
VALID_MT_ON_ORIGINAL_FOUND = ("notify", "auto_replace")
_DEFAULT_COMBINE_POSITION = {"primary": "bottom", "secondary": "top"}


def _validate_combine_format(fmt: str) -> None:
    if fmt not in VALID_COMBINE_FORMATS:
        raise ValueError(f"Invalid combine_format '{fmt}'. Must be one of: {VALID_COMBINE_FORMATS}")


class ProfileRepository(BaseRepository):
    """Repository for language_profiles and assignment table operations."""

    # ---- Profile CRUD ----

    def create_profile(
        self,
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
        _validate_combine_format(combine_format)
        if forced_preference not in VALID_FORCED_PREFERENCES:
            raise ValueError(
                f"Invalid forced_preference '{forced_preference}'. "
                f"Must be one of: {VALID_FORCED_PREFERENCES}"
            )
        if hi_preference not in VALID_HI_PREFERENCES:
            raise ValueError(
                f"Invalid hi_preference '{hi_preference}'. Must be one of: {VALID_HI_PREFERENCES}"
            )
        if forced_scoring not in VALID_FORCED_SCORING:
            raise ValueError(
                f"Invalid forced_scoring '{forced_scoring}'. Must be one of: {VALID_FORCED_SCORING}"
            )
        if mt_on_original_found not in VALID_MT_ON_ORIGINAL_FOUND:
            raise ValueError(
                f"Invalid mt_on_original_found '{mt_on_original_found}'. "
                f"Must be one of: {VALID_MT_ON_ORIGINAL_FOUND}"
            )
        if fallback_chain is None:
            fallback_chain = [translation_backend]
        now = self._now()

        profile = LanguageProfile(
            name=name,
            source_language=source_lang,
            source_language_name=source_name,
            target_languages_json=json.dumps(target_langs),
            target_language_names_json=json.dumps(target_names),
            translation_backend=translation_backend,
            fallback_chain_json=json.dumps(fallback_chain),
            forced_preference=forced_preference,
            hi_preference=hi_preference,
            forced_scoring=forced_scoring,
            prefer_signs=1 if prefer_signs else 0,
            download_full=1 if download_full else 0,
            is_default=0,
            created_at=now,
            updated_at=now,
            must_contain_json=json.dumps(must_contain if must_contain is not None else []),
            must_not_contain_json=json.dumps(
                must_not_contain if must_not_contain is not None else []
            ),
            cutoff_language=cutoff_language or "",
            audio_exclude_languages_json=json.dumps(
                audio_exclude_languages if audio_exclude_languages is not None else []
            ),
            mt_keep_seeking_original=1 if mt_keep_seeking_original else 0,
            mt_on_original_found=mt_on_original_found,
            mt_min_original_score=mt_min_original_score,
            mt_min_original_quality=mt_min_original_quality,
            combine_enabled=1 if combine_enabled else 0,
            combine_format=combine_format,
            combine_languages_json=json.dumps(
                combine_languages if combine_languages is not None else []
            ),
            combine_position_json=json.dumps(
                combine_position if combine_position is not None else _DEFAULT_COMBINE_POSITION
            ),
            enabled_providers_json=(json.dumps(enabled_providers) if enabled_providers else None),
            scoring_preset=(scoring_preset or None),
        )
        self.session.add(profile)
        self._commit()
        return profile.id

    def get_profiles(self) -> list:
        """Get all language profiles, default first."""
        stmt = select(LanguageProfile).order_by(
            LanguageProfile.is_default.desc(),
            LanguageProfile.name.asc(),
        )
        rows = self.session.execute(stmt).scalars().all()
        return [self._row_to_profile(r) for r in rows]

    def get_profile(self, profile_id: int) -> dict | None:
        """Get a language profile by ID."""
        profile = self.session.get(LanguageProfile, profile_id)
        if not profile:
            return None
        return self._row_to_profile(profile)

    def get_default_profile(self) -> dict:
        """Get the default language profile."""
        stmt = select(LanguageProfile).where(LanguageProfile.is_default == 1)
        row = self.session.execute(stmt).scalars().first()

        if not row:
            # Fallback: return first profile
            stmt = select(LanguageProfile).order_by(LanguageProfile.id.asc()).limit(1)
            row = self.session.execute(stmt).scalars().first()

        if not row:
            # No profiles at all -- return synthetic default from config
            s = get_settings()
            return {
                "id": 0,
                "name": "Default",
                "source_language": s.source_language,
                "source_language_name": s.source_language_name,
                "target_languages": [s.target_language],
                "target_language_names": [s.target_language_name],
                "is_default": True,
                # Empty means: use translation_default_backend.
                "translation_backend": "",
                "fallback_chain": [],
            }
        return self._row_to_profile(row)

    def update_profile(self, profile_id: int, **fields) -> bool:
        """Update a language profile's fields. Returns True if found."""
        profile = self.session.get(LanguageProfile, profile_id)
        if not profile:
            return False

        allowed = {
            "name",
            "source_language",
            "source_language_name",
            "target_languages",
            "target_language_names",
            "translation_backend",
            "fallback_chain",
            "forced_preference",
            "hi_preference",
            "forced_scoring",
            "prefer_signs",
            "download_full",
            "must_contain",
            "must_not_contain",
            "cutoff_language",
            "audio_exclude_languages",
            "combine_enabled",
            "combine_format",
            "combine_languages",
            "combine_position",
            "mt_keep_seeking_original",
            "mt_on_original_found",
            "mt_min_original_score",
            "mt_min_original_quality",
            "enabled_providers",
            "scoring_preset",
        }

        # Validate combine_format if provided
        if "combine_format" in fields:
            _validate_combine_format(fields["combine_format"])

        # Validate forced_preference if provided
        if "forced_preference" in fields:
            fp = fields["forced_preference"]
            if fp not in VALID_FORCED_PREFERENCES:
                raise ValueError(
                    f"Invalid forced_preference '{fp}'. Must be one of: {VALID_FORCED_PREFERENCES}"
                )

        # Validate hi_preference if provided
        if "hi_preference" in fields:
            hp = fields["hi_preference"]
            if hp not in VALID_HI_PREFERENCES:
                raise ValueError(
                    f"Invalid hi_preference '{hp}'. Must be one of: {VALID_HI_PREFERENCES}"
                )

        # Validate forced_scoring if provided
        if "forced_scoring" in fields:
            fs = fields["forced_scoring"]
            if fs not in VALID_FORCED_SCORING:
                raise ValueError(
                    f"Invalid forced_scoring '{fs}'. Must be one of: {VALID_FORCED_SCORING}"
                )

        # Validate mt_on_original_found if provided
        if "mt_on_original_found" in fields:
            monf = fields["mt_on_original_found"]
            if monf not in VALID_MT_ON_ORIGINAL_FOUND:
                raise ValueError(
                    f"Invalid mt_on_original_found '{monf}'. "
                    f"Must be one of: {VALID_MT_ON_ORIGINAL_FOUND}"
                )

        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "target_languages":
                profile.target_languages_json = json.dumps(value)
            elif key == "target_language_names":
                profile.target_language_names_json = json.dumps(value)
            elif key == "fallback_chain":
                profile.fallback_chain_json = json.dumps(value)
            elif key == "must_contain":
                profile.must_contain_json = json.dumps(value if isinstance(value, list) else [])
            elif key == "must_not_contain":
                profile.must_not_contain_json = json.dumps(value if isinstance(value, list) else [])
            elif key == "audio_exclude_languages":
                profile.audio_exclude_languages_json = json.dumps(
                    value if isinstance(value, list) else []
                )
            elif key == "combine_enabled":
                profile.combine_enabled = 1 if value else 0
            elif key == "mt_keep_seeking_original":
                profile.mt_keep_seeking_original = 1 if value else 0
            elif key in ("prefer_signs", "download_full"):
                setattr(profile, key, 1 if value else 0)
            elif key == "combine_languages":
                profile.combine_languages_json = json.dumps(
                    value if isinstance(value, list) else []
                )
            elif key == "combine_position":
                profile.combine_position_json = json.dumps(
                    value if isinstance(value, dict) else _DEFAULT_COMBINE_POSITION
                )
            elif key == "enabled_providers":
                # NULL (not "[]") when empty so the column reads as "inherit global"
                profile.enabled_providers_json = (
                    json.dumps(value) if isinstance(value, list) and value else None
                )
            elif key == "scoring_preset":
                profile.scoring_preset = (value or None) if isinstance(value, str) else None
            else:
                setattr(profile, key, value)

        profile.updated_at = self._now()
        self._commit()
        return True

    def set_as_default_for_all(self, profile_id: int) -> bool:
        """Set a profile as default and clear all explicit series/movie assignments.

        This marks the given profile as the global default (is_default=1),
        clears is_default on all other profiles, and removes all explicit
        series_language_profiles / movie_language_profiles rows so every item
        falls back to the new default.  Returns True if the profile was found.
        """
        profile = self.session.get(LanguageProfile, profile_id)
        if not profile:
            return False

        # Clear is_default on all profiles
        all_profiles = self.session.execute(select(LanguageProfile)).scalars().all()
        for p in all_profiles:
            p.is_default = 0

        # Set this profile as default
        profile.is_default = 1
        profile.updated_at = self._now()

        # Remove all explicit assignments — items will now use the default
        self.session.execute(delete(SeriesLanguageProfile))
        self.session.execute(delete(MovieLanguageProfile))

        self._commit()
        return True

    def delete_profile(self, profile_id: int) -> bool:
        """Delete a language profile (cannot delete default). Returns True if deleted."""
        profile = self.session.get(LanguageProfile, profile_id)
        if not profile:
            return False
        if profile.is_default:
            return False  # Cannot delete default profile

        # Cascade-delete series/movie assignments
        self.session.execute(
            delete(SeriesLanguageProfile).where(SeriesLanguageProfile.profile_id == profile_id)
        )
        self.session.execute(
            delete(MovieLanguageProfile).where(MovieLanguageProfile.profile_id == profile_id)
        )
        self.session.delete(profile)
        self._commit()
        return True

    # ---- Series profile assignments ----

    def set_series_profile(
        self, sonarr_series_id: int, profile_id: int, instance_name: str | None = None
    ):
        """Assign a language profile to a series of ``instance_name`` (None = default)."""
        from services.instance_scope import scope_for_key
        from services.standalone_owner_keys import SERIES, claim

        claim(sonarr_series_id, SERIES)
        entry = SeriesLanguageProfile(
            instance_name=scope_for_key(SERIES, sonarr_series_id, instance_name),
            sonarr_series_id=sonarr_series_id,
            profile_id=profile_id,
        )
        self.session.merge(entry)
        self._commit()

    def get_series_profile(self, sonarr_series_id: int, instance_name: str | None = None) -> dict:
        """Get the language profile assigned to a series. Falls back to default.

        A standalone owner key without its own row reads the title's pre-1.18
        assignment where allowed (services/standalone_owner_keys.py).
        """
        from services.standalone_owner_keys import get_row

        mapping = get_row(SeriesLanguageProfile, sonarr_series_id, instance_name)
        row = self.session.get(LanguageProfile, mapping.profile_id) if mapping else None
        if row:
            return self._row_to_profile(row)
        return self.get_default_profile()

    def remove_series_profile(
        self, sonarr_series_id: int, instance_name: str | None = None
    ) -> bool:
        """Remove a series profile assignment. Returns True if deleted."""
        from services.instance_scope import scope_for_key
        from services.standalone_owner_keys import SERIES, claim

        claim(sonarr_series_id, SERIES)
        stmt = delete(SeriesLanguageProfile).where(
            SeriesLanguageProfile.sonarr_series_id == sonarr_series_id,
            SeriesLanguageProfile.instance_name
            == scope_for_key(SERIES, sonarr_series_id, instance_name),
        )
        result = self.session.execute(stmt)
        self._commit()
        return result.rowcount > 0

    # ---- Movie profile assignments ----

    def set_movie_profile(
        self, radarr_movie_id: int, profile_id: int, instance_name: str | None = None
    ):
        """Assign a language profile to a movie of ``instance_name`` (None = default)."""
        from services.instance_scope import scope_for_key
        from services.standalone_owner_keys import MOVIE, claim

        claim(radarr_movie_id, MOVIE)
        entry = MovieLanguageProfile(
            instance_name=scope_for_key(MOVIE, radarr_movie_id, instance_name),
            radarr_movie_id=radarr_movie_id,
            profile_id=profile_id,
        )
        self.session.merge(entry)
        self._commit()

    def get_movie_profile(self, radarr_movie_id: int, instance_name: str | None = None) -> dict:
        """Get the language profile assigned to a movie. Falls back to default.

        Same pre-1.18 fallback for standalone owner keys as series.
        """
        from services.standalone_owner_keys import get_row

        mapping = get_row(MovieLanguageProfile, radarr_movie_id, instance_name)
        row = self.session.get(LanguageProfile, mapping.profile_id) if mapping else None
        if row:
            return self._row_to_profile(row)
        return self.get_default_profile()

    def remove_movie_profile(self, radarr_movie_id: int, instance_name: str | None = None) -> bool:
        """Remove a movie profile assignment. Returns True if deleted."""
        from services.instance_scope import scope_for_key
        from services.standalone_owner_keys import MOVIE, claim

        claim(radarr_movie_id, MOVIE)
        stmt = delete(MovieLanguageProfile).where(
            MovieLanguageProfile.radarr_movie_id == radarr_movie_id,
            MovieLanguageProfile.instance_name
            == scope_for_key(MOVIE, radarr_movie_id, instance_name),
        )
        result = self.session.execute(stmt)
        self._commit()
        return result.rowcount > 0

    # ---- Profile assignments overview ----

    def get_profile_assignments(self, instance_name: str | None = None) -> dict:
        """Return {series: {id: profile}, movies: {id: profile}} for one instance.

        ``instance_name`` None is the default instance: ids of different instances
        would collide in one dict (Forgejo #69).
        """
        from services.instance_scope import scope_for

        series_stmt = select(
            SeriesLanguageProfile.sonarr_series_id,
            SeriesLanguageProfile.profile_id,
        ).where(SeriesLanguageProfile.instance_name == scope_for("series", instance_name))
        series_rows = self.session.execute(series_stmt).all()

        movie_stmt = select(
            MovieLanguageProfile.radarr_movie_id,
            MovieLanguageProfile.profile_id,
        ).where(MovieLanguageProfile.instance_name == scope_for("movie", instance_name))
        movie_rows = self.session.execute(movie_stmt).all()

        return {
            "series": {row[0]: row[1] for row in series_rows},
            "movies": {row[0]: row[1] for row in movie_rows},
        }

    def get_series_profile_map(self, instance_name: str | None = None) -> dict:
        """Get series -> {profile_id, profile_name} for one instance (library enrichment)."""
        from services.instance_scope import scope_for

        stmt = (
            select(
                SeriesLanguageProfile.sonarr_series_id,
                LanguageProfile.id,
                LanguageProfile.name,
            )
            .join(
                LanguageProfile,
                SeriesLanguageProfile.profile_id == LanguageProfile.id,
            )
            .where(SeriesLanguageProfile.instance_name == scope_for("series", instance_name))
        )
        rows = self.session.execute(stmt).all()
        out = {row[0]: {"profile_id": row[1], "profile_name": row[2]} for row in rows}
        # Standalone series still on their pre-1.18 assignment (read-only
        # fallback, services/standalone_owner_keys.py) are listed by owner key.
        from services.standalone_owner_keys import SERIES, readable_legacy_ids

        for standalone_id in readable_legacy_ids(SERIES):
            if standalone_id in out and -standalone_id not in out:
                out[-standalone_id] = out[standalone_id]
        return out

    def get_series_missing_counts(self) -> dict:
        """Get wanted item counts per series: {series_id: count}."""
        stmt = (
            select(WantedItem.sonarr_series_id, func.count())
            .where(
                WantedItem.sonarr_series_id.isnot(None),
                WantedItem.status == "wanted",
            )
            .group_by(WantedItem.sonarr_series_id)
        )
        rows = self.session.execute(stmt).all()
        return {row[0]: row[1] for row in rows}

    # ---- Helpers ----

    def _row_to_profile(self, profile: LanguageProfile) -> dict:
        """Convert a LanguageProfile model to a dict. Parse JSON columns."""
        d = self._to_dict(profile)
        d["is_default"] = bool(d.get("is_default", 0))

        try:
            d["target_languages"] = json.loads(d.get("target_languages_json", "[]"))
        except json.JSONDecodeError:
            d["target_languages"] = []
        if "target_languages_json" in d:
            del d["target_languages_json"]

        try:
            d["target_language_names"] = json.loads(d.get("target_language_names_json", "[]"))
        except json.JSONDecodeError:
            d["target_language_names"] = []
        if "target_language_names_json" in d:
            del d["target_language_names_json"]

        # Translation backend fields (added in Phase 2)
        d["translation_backend"] = d.get("translation_backend", "ollama")
        try:
            d["fallback_chain"] = json.loads(d.get("fallback_chain_json", '["ollama"]'))
        except (json.JSONDecodeError, TypeError):
            d["fallback_chain"] = ["ollama"]
        if "fallback_chain_json" in d:
            del d["fallback_chain_json"]

        # Forced subtitle preference (added in Phase 6)
        d["forced_preference"] = d.get("forced_preference", "disabled")

        # HI subtitle preference (added with profile consolidation)
        d["hi_preference"] = d.get("hi_preference", "include")

        # Forced scoring preference (separate from forced_preference search behavior)
        d["forced_scoring"] = d.get("forced_scoring", "include")
        d["prefer_signs"] = bool(d.get("prefer_signs", 0))
        d["download_full"] = bool(d.get("download_full", 1))

        # Profile filter fields (Phase 4)
        try:
            d["must_contain"] = json.loads(d.pop("must_contain_json", "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["must_contain"] = []
            d.pop("must_contain_json", None)

        try:
            d["must_not_contain"] = json.loads(d.pop("must_not_contain_json", "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["must_not_contain"] = []
            d.pop("must_not_contain_json", None)

        d["cutoff_language"] = d.get("cutoff_language", "") or ""

        try:
            d["audio_exclude_languages"] = json.loads(
                d.pop("audio_exclude_languages_json", "[]") or "[]"
            )
        except (json.JSONDecodeError, TypeError):
            d["audio_exclude_languages"] = []
            d.pop("audio_exclude_languages_json", None)

        # Combined-subtitle fields (V1.6 Feature #1)
        d["combine_enabled"] = bool(d.get("combine_enabled", 0))
        d["combine_format"] = d.get("combine_format", "ass") or "ass"
        try:
            d["combine_languages"] = json.loads(d.pop("combine_languages_json", "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["combine_languages"] = []
            d.pop("combine_languages_json", None)
        try:
            d["combine_position"] = json.loads(d.pop("combine_position_json", "") or "{}") or dict(
                _DEFAULT_COMBINE_POSITION
            )
        except (json.JSONDecodeError, TypeError):
            d["combine_position"] = dict(_DEFAULT_COMBINE_POSITION)
            d.pop("combine_position_json", None)

        # Provider profile fields — empty list = inherit global providers_enabled
        try:
            d["enabled_providers"] = json.loads(d.pop("enabled_providers_json", None) or "[]")
        except (json.JSONDecodeError, TypeError):
            d["enabled_providers"] = []
            d.pop("enabled_providers_json", None)
        if not isinstance(d["enabled_providers"], list):
            d["enabled_providers"] = []
        # Profiles saved before the Forgejo #83 rename hold the old display name.
        d["scoring_preset"] = canonical_preset_name(d.get("scoring_preset", "") or "")

        return d
