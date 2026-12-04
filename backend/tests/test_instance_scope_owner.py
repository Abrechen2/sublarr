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


def _sonarr(names, urls=None):
    urls = urls or {}
    return patch(
        "config.get_sonarr_instances",
        return_value=[{"name": n, "url": urls.get(n, f"http://{n.lower()}:8989")} for n in names],
    )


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
    """Same address under a new name: it is the same Sonarr."""
    with _sonarr(["Old"], {"Old": "http://sonarr:8989"}):
        assert scope_for("series", "Old") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["New"], {"New": "http://sonarr:8989/"}):
        assert scope_for("series", "New") == ""
        assert default_instance_name("series") == "New"


def test_removing_the_owner_never_hands_its_rows_to_the_instance_that_is_left():
    """Codex review (council): [A, B] -> [B] is a removal, not a rename of A to B."""
    with _sonarr(["A", "B"]):
        assert scope_for("series", "A") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["B"]):
        assert scope_for("series", "B") == "B"
        assert scope_for("series", "A") == ""  # A's rows stay A's


def test_a_pin_written_as_a_plain_name_still_reads():
    """The first RC stored the bare name."""
    instance_scope._write_pin_raw("series", "Legacy")
    with _sonarr(["Legacy", "Other"]):
        assert scope_for("series", "Legacy") == ""
        assert scope_for("series", "Other") == "Other"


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


def test_ensure_pinned_pins_both_kinds_from_the_configuration():
    from services.instance_scope import _read_pin, ensure_pinned

    with (
        _sonarr(["A", "B"]),
        patch("config.get_radarr_instances", return_value=[{"name": "R1", "url": "http://r1"}]),
    ):
        ensure_pinned()
    assert _read_pin("series")["name"] == "A"
    assert _read_pin("movie")["name"] == "R1"


def test_ensure_pinned_without_instances_pins_nothing():
    from services.instance_scope import _read_pin, ensure_pinned

    with _sonarr([]), patch("config.get_radarr_instances", return_value=[]):
        ensure_pinned()
    assert _read_pin("series") is None


def test_a_case_different_path_is_another_service_not_a_rename():
    """Codex review: http://proxy/SONARR and http://proxy/sonarr can be two instances."""
    with _sonarr(["A", "B"], {"A": "http://proxy/SONARR", "B": "http://proxy/sonarr"}):
        assert scope_for("series", "A") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["B"], {"B": "http://proxy/sonarr"}):
        assert scope_for("series", "B") == "B"


def test_scheme_and_host_case_do_not_matter_for_a_rename():
    with _sonarr(["Old"], {"Old": "HTTP://Sonarr.Lan:8989/api/"}):
        assert scope_for("series", "Old") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["New"], {"New": "http://sonarr.lan:8989/api"}):
        assert scope_for("series", "New") == ""


# --- review 5 #5: a single-instance install always reads its "" rows ---------------------


def test_renaming_the_only_instance_and_moving_it_keeps_its_rows():
    """Name and address changed in one step: 1.23.0 read the "" rows, so must this."""
    with _sonarr(["Old"], {"Old": "http://old:8989"}):
        assert scope_for("series", "Old") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["New"], {"New": "http://new.lan:8989"}):
        assert scope_for("series", "New") == ""
        assert default_instance_name("series") == "New"
    assert instance_scope._read_pin("series")["name"] == "New"


def test_deleting_the_only_instance_and_adding_another_keeps_the_rows():
    with _sonarr(["Old"], {"Old": "http://old:8989"}):
        assert scope_for("series", "Old") == ""
    with _sonarr([]):
        assert scope_for("series", "Old") == ""
    with _sonarr(["New"], {"New": "http://new.lan:8989"}):
        assert scope_for("series", "New") == ""
        assert default_instance_name("series") == "New"


def test_the_same_process_sees_the_single_instance_change_too():
    """No restart between the two configurations (the cache must not hold the old name)."""
    with _sonarr(["Old"], {"Old": "http://old:8989"}):
        assert scope_for("series", "Old") == ""
    with _sonarr(["New"], {"New": "http://new.lan:8989"}):
        assert scope_for("series", "New") == ""


def test_a_stale_name_on_a_single_instance_install_is_the_default_scope():
    """Rows written under the old name of the only instance are still that instance's."""
    with _sonarr(["Old"]):
        scope_for("series", "Old")
    with _sonarr(["New"], {"New": "http://elsewhere:1"}):
        assert scope_for("series", "Old") == ""


def test_an_install_that_had_two_instances_never_promotes_the_one_left():
    """Multi-instance rule unchanged, also when the second instance came later and
    the process never restarted: [A] -> [A, B] -> [B] leaves B on its own key."""
    with _sonarr(["A"]):
        assert scope_for("series", "A") == ""
    with _sonarr(["A", "B"]):
        assert scope_for("series", "B") == "B"
    with _sonarr(["B"]):
        assert scope_for("series", "B") == "B"
        assert scope_for("series", "A") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["B"]):
        assert scope_for("series", "B") == "B"


def test_a_former_multi_install_still_follows_a_rename_by_address():
    with _sonarr(["A", "B"], {"A": "http://a:1", "B": "http://b:1"}):
        scope_for("series", "A")
    with _sonarr(["A"], {"A": "http://a:1"}):
        assert scope_for("series", "A") == ""
    instance_scope.forget_owner_cache()
    with _sonarr(["Renamed"], {"Renamed": "http://a:1"}):
        assert scope_for("series", "Renamed") == ""
        assert scope_for("series", "B") == "B"


def test_request_instance_is_none_for_the_single_instance_after_such_a_change(app_ctx):
    from routes._instance import request_instance

    with _sonarr(["Old"], {"Old": "http://old:8989"}):
        scope_for("series", "Old")
    instance_scope.forget_owner_cache()
    with _sonarr(["New"], {"New": "http://new.lan:8989"}), app_ctx.test_request_context("/"):
        assert request_instance("series") is None
