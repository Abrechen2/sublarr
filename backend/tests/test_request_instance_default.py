"""Without ?instance= a request addresses the owner of the default key (Forgejo #69).

The client and the stored scope must name the same instance. After a reorder the first
configured instance is no longer the owner, so "no name" cannot mean "first client".
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from routes._instance import request_instance
from services import instance_scope


def _names(*names):
    return patch(
        "config.get_sonarr_instances",
        return_value=[{"name": n, "url": f"http://{n.lower()}"} for n in names],
    )


_APP = {}


@pytest.fixture(autouse=True)
def _fresh(app_ctx):
    _APP["app"] = app_ctx
    instance_scope.forget_owner_cache()
    yield
    instance_scope.forget_owner_cache()


def _ask(query=""):
    with _APP["app"].test_request_context(f"/x{query}"):
        return request_instance("series")


def test_no_name_is_the_pinned_owner_after_a_reorder():
    with _names("A", "B"):
        instance_scope.ensure_pinned()
        assert _ask() == "A"
    instance_scope.forget_owner_cache()
    with _names("B", "A"):
        assert _ask() == "A"


def test_a_named_instance_wins():
    with _names("A", "B"):
        instance_scope.ensure_pinned()
        assert _ask("?instance=B") == "B"


def test_an_unknown_name_falls_back_to_the_owner():
    with _names("A", "B"):
        instance_scope.ensure_pinned()
        assert _ask("?instance=nope") == "A"


def test_a_single_instance_install_names_nothing():
    with _names("Only"):
        assert _ask() is None


def test_a_removed_owner_resolves_to_the_first_remaining_instance():
    with _names("A", "B"):
        instance_scope.ensure_pinned()
    instance_scope.forget_owner_cache()
    with _names("B", "C"):
        assert _ask() == "B"
        # and its scope is its own key, never the removed owner's ""
        assert instance_scope.scope_for("series", "B") == "B"


def test_a_removed_owner_with_one_instance_left_names_it():
    with _names("A", "B"):
        instance_scope.ensure_pinned()
    instance_scope.forget_owner_cache()
    with _names("B"):
        assert _ask() == "B"
