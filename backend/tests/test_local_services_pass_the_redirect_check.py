"""A service on the same machine (127.0.0.1) still answers its health check.

Checking every redirect hop must not turn the first request to a configured loopback
service into a refusal: LibreTranslate, subgen, Sonarr, Radarr and the media server
commonly run on the host (code review of 1.24.0, finding 4). Only the configured host
is exempt; a redirect to another loopback service stays blocked.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def _ok(payload=None):
    resp = MagicMock()
    resp.status_code = 200
    resp.is_redirect = False
    resp.headers = {}
    resp.json.return_value = payload if payload is not None else []
    return resp


def test_libretranslate_on_loopback_is_healthy():
    from translation.libretranslate import LibreTranslateBackend

    backend = LibreTranslateBackend(url="http://127.0.0.1:5000")
    with patch("requests.get", return_value=_ok([{"code": "de"}])):
        healthy, message = backend.health_check()
    assert healthy, message


def test_subgen_on_loopback_is_healthy():
    from whisper.subgen_backend import SubgenBackend

    backend = SubgenBackend(endpoint="http://127.0.0.1:9000")
    with patch("requests.get", return_value=_ok()):
        healthy, message = backend.health_check()
    assert healthy, message


def test_the_arr_title_cache_reads_a_loopback_sonarr():
    from services.arr_title_cache import _fetch_arr_titles

    resp = _ok([{"id": 7, "title": "Show"}])
    resp.raise_for_status = lambda: None
    with patch("requests.get", return_value=resp):
        titles = _fetch_arr_titles(
            [{"url": "http://127.0.0.1:8989", "api_key": "k"}], "/api/v3/series", "id"
        )
    assert titles == {7: "Show"}


@pytest.mark.parametrize(
    "target",
    ["http://169.254.169.254/", "http://127.0.0.1:9999/other"],
)
def test_a_redirect_from_the_loopback_service_to_elsewhere_is_still_refused(target):
    from security_utils import get_with_checked_redirects

    redirect = MagicMock()
    redirect.is_redirect = True
    redirect.headers = {"Location": target}
    with patch("requests.get", return_value=redirect), pytest.raises(ValueError):
        get_with_checked_redirects("http://127.0.0.1:5000/x", allow_loopback=True)
