"""Ktuvit's TMDB lookup reads its key from configuration, never from the code.

The upstream bundle shipped a TMDB key as a literal. Sublarr's copy takes it
from the bundle setting ``tmdb_api_key`` or, when that is empty, from
Sublarr's own ``tmdb_api_key`` setting (UI or ``SUBLARR_TMDB_API_KEY``). A
lookup without any key fails as an authentication error that names the
missing setting, instead of quietly finding nothing.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from providers.base import ProviderAuthError, VideoQuery
from providers.hub import BUNDLES_DIR, _load_impl, build_provider_class, verify_bundle

KTUVIT_DIR = Path(BUNDLES_DIR) / "ktuvit"
MANIFEST = json.loads((KTUVIT_DIR / "provider.json").read_text(encoding="utf-8"))
HEBREW = [{"alpha3": "heb", "hi": False, "forced": False}]


class _Response:
    def __init__(self, payload):
        self.status = 200
        self.body = json.dumps(payload).encode()
        self.headers = {}


def _impl():
    impl = _load_impl("ktuvit", str(KTUVIT_DIR), MANIFEST)()
    impl._ensure_authenticated = lambda config: {}
    impl._query = lambda *args, **kwargs: []
    return impl


def _record_tmdb_calls(impl):
    calls = []

    def fake_get(url, headers, cookies, timeout=None):
        calls.append((url, dict(headers)))
        if "/search/" in url:
            return _Response({"results": [{"id": 42}]})
        return _Response({"imdb_id": "tt0000042"})

    impl._http_get = fake_get
    return calls


def test_the_bundle_still_matches_its_manifest():
    assert verify_bundle(str(KTUVIT_DIR), MANIFEST) == []


def test_no_tmdb_key_literal_is_left_in_the_bundle():
    source = (KTUVIT_DIR / "provider.py").read_text(encoding="utf-8")
    assert not re.search(r"TMDB_API_KEY\s*=\s*['\"]", source)
    assert not re.search(r"['\"][0-9a-f]{32}['\"]", source)


def test_the_tmdb_key_is_an_optional_secret_setting():
    schema = MANIFEST["config_schema"]
    assert "tmdb_api_key" in schema["properties"]
    assert "tmdb_api_key" not in schema["required"]
    assert "tmdb_api_key" in MANIFEST["secret_fields"]


def test_a_lookup_without_a_key_names_the_missing_setting():
    impl = _impl()
    calls = _record_tmdb_calls(impl)
    with pytest.raises(PermissionError, match="TMDB API key"):
        impl.search({"kind": "movie", "title": "Some Film"}, HEBREW, {})
    assert calls == []


def test_a_video_with_an_imdb_id_needs_no_tmdb_key():
    impl = _impl()
    calls = _record_tmdb_calls(impl)
    assert impl.search({"kind": "movie", "title": "Film", "imdb_id": "tt1"}, HEBREW, {}) == []
    assert calls == []


def test_a_v3_api_key_travels_as_the_api_key_parameter():
    impl = _impl()
    calls = _record_tmdb_calls(impl)
    impl.search({"kind": "movie", "title": "Film"}, HEBREW, {"tmdb_api_key": "abc123"})
    assert calls and all("api_key=abc123" in url for url, _headers in calls)
    assert all("Authorization" not in headers for _url, headers in calls)


def test_a_read_access_token_travels_as_a_bearer_header():
    token = "eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiJ4In0.sig"
    impl = _impl()
    calls = _record_tmdb_calls(impl)
    impl.search({"kind": "episode", "series": "Show"}, HEBREW, {"tmdb_api_key": token})
    assert calls and all(headers.get("Authorization") == f"Bearer {token}" for _u, headers in calls)
    assert all("api_key=" not in url for url, _headers in calls)


# -- adapter: Sublarr's own TMDB setting fills an empty bundle setting --------


def _provider(**config):
    cls = build_provider_class("ktuvit", str(KTUVIT_DIR), MANIFEST)
    return cls(**{"email": "a@b.c", "hashed_password": "x", **config})


def test_the_central_tmdb_setting_fills_an_empty_bundle_setting():
    provider = _provider()
    with patch("config.get_settings", return_value=SimpleNamespace(tmdb_api_key="central")):
        assert provider._bundle_config()["tmdb_api_key"] == "central"


def test_the_bundle_setting_wins_over_the_central_one():
    provider = _provider(tmdb_api_key="own")
    with patch("config.get_settings", return_value=SimpleNamespace(tmdb_api_key="central")):
        assert provider._bundle_config()["tmdb_api_key"] == "own"


def test_a_search_without_any_key_is_an_auth_error_for_the_provider():
    provider = _provider()
    provider._impl = _impl()
    query = VideoQuery(title="Some Film", languages=["he"], file_path="/media/Some Film (2020).mkv")
    with (
        patch("config.get_settings", return_value=SimpleNamespace(tmdb_api_key="")),
        patch.object(provider, "_network_guard", return_value=_NullContext()),
        pytest.raises(ProviderAuthError, match="TMDB API key"),
    ):
        provider.search(query)


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
