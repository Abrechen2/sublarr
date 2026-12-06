"""Sonarr and Radarr answer slowly on some setups: the request timeout is a setting.

Discord, 2026-12-06: a Sonarr that needs 16-18 s ran into the fixed 15 s limit on every
call; the user raised it by script. ``arr_request_timeout`` (1-300 s, default 15) is
read at call time by both clients.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

import radarr_client
import sonarr_client
from config_settings import UISettings


@pytest.fixture(params=[sonarr_client, radarr_client], ids=["sonarr", "radarr"])
def module(request):
    return request.param


def _client(module):
    cls = getattr(module, "SonarrClient" if module is sonarr_client else "RadarrClient")
    return cls("http://arr.local:8989", "key")


def test_the_default_is_fifteen_seconds(module):
    assert UISettings.model_fields["arr_request_timeout"].default == 15
    with patch.object(module, "get_settings", return_value=MagicMock(arr_request_timeout=15)):
        assert module.request_timeout() == 15


def test_the_configured_value_reaches_the_request(module):
    client = _client(module)
    response = MagicMock(status_code=200)
    response.json.return_value = []
    with (
        patch.object(module, "get_settings", return_value=MagicMock(arr_request_timeout=60)),
        patch.object(module, "get_with_checked_redirects", return_value=response) as get,
    ):
        client._get("/system/status")
    assert get.call_args.kwargs["timeout"] == 60


def test_a_post_uses_the_configured_value_too(module):
    client = _client(module)
    response = MagicMock(status_code=200)
    response.json.return_value = {}
    with (
        patch.object(module, "get_settings", return_value=MagicMock(arr_request_timeout=45)),
        patch.object(client.session, "post", return_value=response) as post,
    ):
        client._post("/command", {"name": "RescanSeries"})
    assert post.call_args.kwargs["timeout"] == 45


@pytest.mark.parametrize("bad", [0, -5, 301, "abc", None])
def test_an_unusable_value_falls_back_to_the_default(module, bad):
    with patch.object(module, "get_settings", return_value=MagicMock(arr_request_timeout=bad)):
        assert module.request_timeout() == 15


def test_the_setting_rejects_values_outside_one_to_three_hundred():
    from pydantic import ValidationError

    for bad in (0, 301):
        with pytest.raises(ValidationError):
            UISettings(arr_request_timeout=bad)
    assert UISettings(arr_request_timeout=300).arr_request_timeout == 300
