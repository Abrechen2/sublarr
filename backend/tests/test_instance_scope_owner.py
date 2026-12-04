"""Which instance owns the default ("") key must not follow the configuration.

Codex review of 1.24.0, finding 1: with [A, B] A/12 is stored as ("", 12) and B/12 as
("B", 12). Reordering to [B, A], or removing B, must not hand A's rows to another instance.
The owner of the default key is pinned the first time it is needed.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services import instance_scope
from services.instance_scope import default_instance_name, scope_for


def _sonarr(names):
    return patch("config.get_sonarr_instances", return_value=[{"name": n} for n in names])


@pytest.fixture(autouse=True)
def _fresh(app_ctx):
    instance_scope.forget_owner_cache()
    yield
    instance_scope.forget_owner_cache()


def test_reordering_the_instances_does_not_change_the_owner():
    with _sonarr(["A", "B"]):
        assert scope_for("series", "A") == ""
        assert scope_for("series", "B") == "B"
    instance_scope.forget_owner_cache()  # a new process reads the pin from the database
    with _sonarr(["B", "A"]):
        assert scope_for("series", "A") == ""
        assert scope_for("series", "B") == "B"
        assert default_instance_name("series") == "A"


def test_removing_the_second_instance_does_not_hand_its_rows_to_the_first():
    with _sonarr(["A", "B"]):
        scope_for("series", "A")
    with _sonarr(["A"]):
        assert scope_for("series", "B") == "B"  # stale item of the removed instance
        assert scope_for("series", "A") == ""


def test_adding_a_second_instance_keeps_the_first_as_owner():
    with _sonarr(["Only"]):
        assert scope_for("series", "Only") == ""
    with _sonarr(["Only", "Second"]):
        assert scope_for("series", "Only") == ""
        assert scope_for("series", "Second") == "Second"


def test_renaming_the_only_instance_keeps_its_rows():
    with _sonarr(["Old"]):
        assert scope_for("series", "Old") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["New"]):
        assert scope_for("series", "New") == ""
        # and it stays the owner afterwards
        assert default_instance_name("series") == "New"


def test_removing_the_owner_when_others_remain_does_not_promote_one_of_them():
    with _sonarr(["A", "B"]):
        scope_for("series", "A")
    with _sonarr(["B", "C"]):
        assert scope_for("series", "B") == "B"
        assert scope_for("series", "C") == "C"


def test_movies_and_series_pin_separately():
    with (
        _sonarr(["S1", "S2"]),
        patch("config.get_radarr_instances", return_value=[{"name": "R1"}, {"name": "R2"}]),
    ):
        assert scope_for("series", "S1") == ""
        assert scope_for("movie", "R1") == ""
        assert scope_for("movie", "R2") == "R2"
