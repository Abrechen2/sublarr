"""Two instances share an id; their rows do not (Forgejo #69)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import (
    FansubPreference,
    MovieSettings,
    SeriesLanguageProfile,
    SeriesSettings,
)
from db.repositories.fansub_prefs import FansubPreferenceRepository
from db.repositories.profiles import ProfileRepository
from extensions import db
from services.standalone_owner_keys import get_row, row_for_write

_TWO = [
    {"name": "Sonarr 1", "url": "http://s1:8989", "api_key": "k"},
    {"name": "Sonarr 4K", "url": "http://s2:8989", "api_key": "k"},
]


def _now():
    return datetime.now(UTC)


@pytest.fixture
def two_instances(app_ctx):
    import radarr_client
    import sonarr_client

    sonarr_client.invalidate_client()
    radarr_client.invalidate_client()
    with (
        patch("config.get_sonarr_instances", return_value=_TWO),
        patch(
            "config.get_radarr_instances",
            return_value=[
                {"name": "R1", "url": "http://r1", "api_key": "k"},
                {"name": "R2", "url": "http://r2", "api_key": "k"},
            ],
        ),
    ):
        yield app_ctx
    sonarr_client.invalidate_client()
    radarr_client.invalidate_client()


def _profile(name):
    return ProfileRepository().create_profile(name, "en", "English", ["de"], ["German"])


def test_each_instance_has_its_own_profile_for_the_same_series(two_instances):
    repo = ProfileRepository()
    german = _profile("german")
    english = _profile("english")
    repo.set_series_profile(12, german, "Sonarr 1")
    repo.set_series_profile(12, english, "Sonarr 4K")
    assert repo.get_series_profile(12, "Sonarr 1")["name"] == "german"
    assert repo.get_series_profile(12, "Sonarr 4K")["name"] == "english"
    # the default instance is the first one, and no name is the default instance
    assert repo.get_series_profile(12)["name"] == "german"
    assert db.session.query(SeriesLanguageProfile).count() == 2


def test_removing_an_assignment_touches_only_its_instance(two_instances):
    repo = ProfileRepository()
    pid = _profile("p")
    repo.set_series_profile(12, pid, "Sonarr 1")
    repo.set_series_profile(12, pid, "Sonarr 4K")
    assert repo.remove_series_profile(12, "Sonarr 4K") is True
    assert repo.get_series_profile(12, "Sonarr 1")["name"] == "p"


def test_assignments_are_listed_per_instance(two_instances):
    repo = ProfileRepository()
    one, two = _profile("one"), _profile("two")
    repo.set_series_profile(12, one, "Sonarr 1")
    repo.set_series_profile(12, two, "Sonarr 4K")
    assert repo.get_profile_assignments()["series"] == {12: one}
    assert repo.get_profile_assignments("Sonarr 4K")["series"] == {12: two}


def test_series_settings_do_not_bleed_between_instances(two_instances):
    row = row_for_write(SeriesSettings, 12, "Sonarr 4K", absolute_order=1, updated_at=_now())
    db.session.commit()
    assert row.instance_name == "Sonarr 4K"
    assert get_row(SeriesSettings, 12, "Sonarr 4K").absolute_order == 1
    assert get_row(SeriesSettings, 12) is None
    assert get_row(SeriesSettings, 12, "Sonarr 1") is None


def test_the_default_instance_keeps_the_empty_name(two_instances):
    row = row_for_write(SeriesSettings, 7, "Sonarr 1", absolute_order=1, updated_at=_now())
    db.session.commit()
    assert row.instance_name == ""
    assert get_row(SeriesSettings, 7) is row


def test_movie_settings_follow_the_radarr_instances(two_instances):
    row_for_write(MovieSettings, 3, "R2", updated_at=_now())
    db.session.commit()
    assert get_row(MovieSettings, 3, "R2") is not None
    assert get_row(MovieSettings, 3) is None


def test_fansub_preferences_are_per_instance(two_instances):
    repo = FansubPreferenceRepository()
    repo.set_fansub_prefs(12, ["A"], [], 20, "Sonarr 1")
    repo.set_fansub_prefs(12, ["B"], ["C"], 5, "Sonarr 4K")
    assert repo.get_fansub_prefs(12, "Sonarr 1")["preferred_groups"] == ["A"]
    assert repo.get_fansub_prefs(12, "Sonarr 4K")["preferred_groups"] == ["B"]
    repo.delete_fansub_prefs(12, "Sonarr 4K")
    assert repo.get_fansub_prefs(12, "Sonarr 4K") is None
    assert repo.get_fansub_prefs(12, "Sonarr 1") is not None
    assert db.session.query(FansubPreference).count() == 1


def test_a_standalone_title_keeps_the_default_key_whatever_instance_name_it_carries(two_instances):
    """Negative ids are owner keys of standalone titles, not Sonarr ids (council review)."""
    repo = ProfileRepository()
    pid = _profile("standalone-profile")
    repo.set_series_profile(-3, pid)  # how the UI writes it
    assert repo.get_series_profile(-3, "standalone")["name"] == "standalone-profile"
    row = row_for_write(SeriesSettings, -3, "standalone", updated_at=_now())
    db.session.commit()
    assert row.instance_name == ""
    assert get_row(SeriesSettings, -3, "standalone") is row
