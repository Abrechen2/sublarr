"""Tests for scoring preset endpoints and validation."""

import json
import os

import pytest


@pytest.fixture(autouse=True)
def set_media_path(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBLARR_MEDIA_PATH", str(tmp_path))
    from config import reload_settings

    reload_settings()
    yield
    reload_settings()


class TestPresetValidation:
    def test_valid_episode_preset(self):
        from scoring_presets import validate_preset

        preset = {
            "name": "Test",
            "description": "Test preset",
            "type": "episode",
            "weights": {"episode": {"hash": 359, "series": 180}},
            "provider_modifiers": {},
        }
        assert validate_preset(preset) is True

    def test_valid_movie_preset(self):
        from scoring_presets import validate_preset

        preset = {
            "name": "Movies",
            "weights": {"movie": {"hash": 119, "title": 60}},
            "provider_modifiers": {"opensubtitles": 10},
        }
        assert validate_preset(preset) is True

    def test_valid_both_preset(self):
        from scoring_presets import validate_preset

        preset = {
            "name": "Both",
            "weights": {
                "episode": {"hash": 359},
                "movie": {"hash": 119},
            },
            "provider_modifiers": {},
        }
        assert validate_preset(preset) is True

    def test_missing_name_invalid(self):
        from scoring_presets import validate_preset

        assert validate_preset({"weights": {}}) is False

    def test_invalid_weight_key(self):
        from scoring_presets import validate_preset

        preset = {
            "name": "Bad",
            "weights": {"episode": {"nonexistent_key": 999}},
            "provider_modifiers": {},
        }
        assert validate_preset(preset) is False

    def test_invalid_score_type(self):
        from scoring_presets import validate_preset

        preset = {
            "name": "Bad",
            "weights": {"special": {"hash": 359}},
            "provider_modifiers": {},
        }
        assert validate_preset(preset) is False

    def test_empty_weights_valid(self):
        from scoring_presets import validate_preset

        assert validate_preset({"name": "Empty", "weights": {}, "provider_modifiers": {}}) is True

    def test_not_dict_invalid(self):
        from scoring_presets import validate_preset

        assert validate_preset([]) is False
        assert validate_preset("string") is False
        assert validate_preset(None) is False


class TestBundledPresets:
    def test_load_bundled_presets_returns_list(self):
        from scoring_presets import load_bundled_presets

        presets = load_bundled_presets()
        assert isinstance(presets, list)
        assert len(presets) >= 3  # anime, movies, tv

    def test_bundled_preset_names(self):
        from scoring_presets import load_bundled_presets

        names = {p["name"] for p in load_bundled_presets()}
        assert {"Sublarr Anime", "Sublarr TV", "Sublarr Movies", "Bazarr defaults"} <= names

    def test_get_bundled_preset_anime(self):
        from scoring_presets import get_bundled_preset

        preset = get_bundled_preset("Sublarr Anime")
        assert preset is not None
        assert preset["name"] == "Sublarr Anime"
        assert "episode" in preset["weights"]

    def test_get_bundled_preset_not_found(self):
        from scoring_presets import get_bundled_preset

        assert get_bundled_preset("DoesNotExist") is None


class TestPresetIdsAndBazarr:
    """Display names changed (Forgejo #83); ids and old names keep resolving."""

    @pytest.mark.parametrize(
        ("key", "expected"),
        [
            ("anime", "Sublarr Anime"),
            ("Anime", "Sublarr Anime"),
            ("tv", "Sublarr TV"),
            ("TV", "Sublarr TV"),
            ("movies", "Sublarr Movies"),
            ("Movies", "Sublarr Movies"),
            ("bazarr", "Bazarr defaults"),
            ("Bazarr defaults", "Bazarr defaults"),
        ],
    )
    def test_ids_and_legacy_names_resolve(self, key, expected):
        from scoring_presets import canonical_preset_name, get_bundled_preset

        assert get_bundled_preset(key)["name"] == expected
        assert canonical_preset_name(key) == expected

    def test_unknown_key_is_left_alone(self):
        from scoring_presets import canonical_preset_name

        assert canonical_preset_name("Custom") == "Custom"
        assert canonical_preset_name("") == ""

    def test_listing_carries_stable_ids(self):
        from scoring_presets import load_bundled_presets

        ids = {p["id"]: p["name"] for p in load_bundled_presets()}
        assert ids == {
            "anime": "Sublarr Anime",
            "tv": "Sublarr TV",
            "movies": "Sublarr Movies",
            "bazarr": "Bazarr defaults",
        }

    def test_bazarr_preset_carries_bazarr_default_weights(self):
        from scoring_presets import get_bundled_preset, validate_preset

        preset = get_bundled_preset("bazarr")
        assert validate_preset(preset)
        assert preset["type"] == "both"
        assert preset["weights"]["episode"] == {
            "hash": 359,
            "series": 180,
            "year": 90,
            "season": 30,
            "episode": 30,
            "release_group": 14,
            "source": 7,
            "audio_codec": 3,
            "resolution": 2,
            "hearing_impaired": 1,
        }
        assert preset["weights"]["movie"] == {
            "hash": 119,
            "title": 60,
            "year": 30,
            "release_group": 13,
            "source": 7,
            "audio_codec": 3,
            "resolution": 2,
            "hearing_impaired": 1,
        }
        assert preset["provider_modifiers"] == {}

    def test_the_description_says_the_thresholds_are_not_applied(self):
        from scoring_presets import get_bundled_preset

        assert "90" in get_bundled_preset("bazarr")["description"]

    def test_a_stored_profile_with_the_old_name_reads_back_canonical(self):
        from tests.test_profile_filter_api import _call_row_to_profile, _make_profile_dict

        row = _make_profile_dict()
        row["scoring_preset"] = "Anime"
        assert _call_row_to_profile(row)["scoring_preset"] == "Sublarr Anime"

    def test_saving_a_profile_with_the_old_name_stores_the_new_one(self):
        from services.profile_service import _clean_scoring_preset

        assert _clean_scoring_preset("TV") == "Sublarr TV"


class TestPresetEndpoints:
    def test_list_presets(self, client):
        resp = client.get("/api/v1/scoring/presets")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, list)
        names = [p["name"] for p in data]
        assert "Sublarr Anime" in names

    def test_get_preset_by_name(self, client):
        resp = client.get("/api/v1/scoring/presets/Sublarr Anime")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["name"] == "Sublarr Anime"
        assert "weights" in data

    def test_get_preset_not_found(self, client):
        resp = client.get("/api/v1/scoring/presets/DoesNotExist")
        assert resp.status_code == 404

    def test_import_preset(self, client):
        preset = {
            "name": "TestImport",
            "weights": {"episode": {"hash": 400, "series": 200}},
            "provider_modifiers": {"opensubtitles": 15},
        }
        resp = client.post(
            "/api/v1/scoring/presets/import",
            json=preset,
            content_type="application/json",
        )
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "ok"
        assert data["preset"] == "TestImport"

    def test_import_invalid_preset(self, client):
        resp = client.post(
            "/api/v1/scoring/presets/import",
            json={"bad": "data"},
            content_type="application/json",
        )
        assert resp.status_code == 400

    def test_import_preset_updates_weights(self, client):
        """Import applies weights to the DB and invalidates cache."""
        preset = {
            "name": "CacheTest",
            "weights": {"episode": {"hash": 500}},
            "provider_modifiers": {},
        }
        resp = client.post("/api/v1/scoring/presets/import", json=preset)
        assert resp.status_code == 200

        # Verify weights are stored
        weights_resp = client.get("/api/v1/scoring/weights")
        assert weights_resp.status_code == 200
        weights = weights_resp.get_json()
        assert weights["episode"]["hash"] == 500


class TestPresetImportBoundsAndAtomicity:
    """An invalid or failing import changes nothing (Forgejo #56)."""

    def _series_weight(self, client):
        # Read the table itself: GET /scoring/weights is response-cached, and a
        # failed import does not invalidate that cache.
        from db.scoring import get_all_scoring_weights

        with client.application.app_context():
            return get_all_scoring_weights()["episode"]["series"]

    @pytest.mark.parametrize(
        "preset",
        [
            {"weights": {"episode": {"series": 42}, "movie": {"title": 10**24}}},
            {"weights": {"episode": {"series": 42}}, "provider_modifiers": {"x": 10**24}},
            {"weights": {"episode": {"series": 42}}, "provider_modifiers": {"x": 101}},
            {"weights": {"episode": {"series": True}}},
        ],
    )
    def test_out_of_range_values_are_a_400_and_change_nothing(self, client, preset):
        before = self._series_weight(client)
        resp = client.post("/api/v1/scoring/presets/import", json={"name": "bad", **preset})
        assert resp.status_code == 400
        assert self._series_weight(client) == before

    def test_a_failure_while_saving_rolls_back_every_value(self, client, monkeypatch):
        from db.repositories.scoring import ScoringRepository

        def boom(self, provider_name, modifier):
            raise RuntimeError("disk full")

        monkeypatch.setattr(ScoringRepository, "set_provider_modifier", boom)
        before = self._series_weight(client)
        resp = client.post(
            "/api/v1/scoring/presets/import",
            json={
                "name": "half",
                "weights": {"episode": {"series": 42}},
                "provider_modifiers": {"opensubtitles": 20},
            },
        )
        assert resp.status_code == 500
        assert self._series_weight(client) == before

    def test_bounds_accept_the_edges(self):
        from scoring_presets import (
            MAX_PROVIDER_MODIFIER,
            MAX_WEIGHT,
            MIN_PROVIDER_MODIFIER,
            MIN_WEIGHT,
            validate_preset,
        )

        assert validate_preset(
            {
                "name": "edges",
                "weights": {"episode": {"hash": MAX_WEIGHT, "series": MIN_WEIGHT}},
                "provider_modifiers": {"a": MAX_PROVIDER_MODIFIER, "b": MIN_PROVIDER_MODIFIER},
            }
        )
