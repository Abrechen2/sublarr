"""Which key a Sonarr/Radarr instance's rows are stored under (Forgejo #69)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services.instance_scope import default_instance_name, scope_for

_TWO = [{"name": "Sonarr 1"}, {"name": "Sonarr 4K"}]


def _sonarr(instances):
    return patch("config.get_sonarr_instances", return_value=instances)


def test_no_instance_is_the_default_scope():
    with _sonarr(_TWO):
        assert scope_for("series", None) == ""
        assert scope_for("series", "") == ""


def test_the_first_instance_is_the_default_scope():
    with _sonarr(_TWO):
        assert default_instance_name("series") == "Sonarr 1"
        assert scope_for("series", "Sonarr 1") == ""


def test_a_further_instance_has_its_own_scope():
    with _sonarr(_TWO):
        assert scope_for("series", "Sonarr 4K") == "Sonarr 4K"


def test_a_single_instance_is_always_the_default():
    with _sonarr([{"name": "Only"}]):
        assert scope_for("series", "Only") == ""


def test_an_instance_that_is_no_longer_configured_keeps_its_own_scope():
    with _sonarr(_TWO):
        assert scope_for("series", "Gone") == "Gone"


def test_without_any_instance_everything_is_the_default():
    with _sonarr([]):
        assert scope_for("series", "Whatever") == ""
        assert default_instance_name("series") is None


def test_movies_use_the_radarr_instances():
    with patch("config.get_radarr_instances", return_value=[{"name": "R1"}, {"name": "R2"}]):
        assert scope_for("movie", "R1") == ""
        assert scope_for("movie", "R2") == "R2"


def test_a_failing_lookup_falls_back_to_the_default_scope():
    with patch("config.get_sonarr_instances", side_effect=RuntimeError("no settings")):
        assert scope_for("series", "Sonarr 4K") == ""


@pytest.mark.parametrize("kind", ["series", "movie"])
def test_default_name_is_none_when_unreadable(kind):
    with (
        patch("config.get_sonarr_instances", side_effect=RuntimeError),
        patch("config.get_radarr_instances", side_effect=RuntimeError),
    ):
        assert default_instance_name(kind) is None


def test_the_sql_filters_agree_with_scope_for_after_a_rename():
    """A wanted row that still carries the instance's former name belongs to the only instance."""
    import sqlalchemy as sa

    from services.instance_scope import instance_filter, scope_matches

    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE w (instance_name TEXT, scope TEXT)"))
        conn.execute(sa.text("INSERT INTO w VALUES ('Old name', ''), ('Only', ''), (NULL, '')"))
        table = sa.table("w", sa.column("instance_name"), sa.column("scope"))
        with _sonarr([{"name": "Only"}]):
            assert scope_for("series", "Old name") == ""
            kept = conn.execute(
                sa.select(sa.func.count())
                .select_from(table)
                .where(instance_filter("series", table.c.instance_name, "Only"))
            ).scalar()
            joined = conn.execute(
                sa.select(sa.func.count())
                .select_from(table)
                .where(scope_matches("series", table.c.scope, table.c.instance_name))
            ).scalar()
    assert kept == 3 and joined == 3
