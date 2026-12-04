"""The Subliminal adapter refuses a download link that points inside the network (Forgejo #82)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import providers._vendor  # noqa: F401 — puts the vendored subliminal on the path
from providers.base import ProviderError, SubtitleResult
from providers.subliminal_adapter import SubliminalProviderAdapter


def _adapter():
    adapter = object.__new__(SubliminalProviderAdapter)
    adapter.name = "subliminal_test"
    adapter._impl = MagicMock()
    return adapter


def _result(link):
    sub = SimpleNamespace(download_link=link, content=b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")
    result = MagicMock(spec=SubtitleResult)
    result.provider_data = {"subliminal_subtitle": sub}
    return result


@pytest.mark.parametrize(
    "link",
    [
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.1:8080/secret",
        "http://192.168.1.10/admin",
        "file:///etc/passwd",
    ],
)
def test_an_internal_download_link_is_refused(link):
    adapter = _adapter()
    with pytest.raises(ProviderError):
        adapter.download(_result(link))
    adapter._impl.download_subtitle.assert_not_called()


def test_a_public_link_and_a_link_less_subtitle_download_as_before():
    adapter = _adapter()
    assert adapter.download(_result("http://93.184.216.34/sub.zip")).startswith(b"1\n")
    adapter._impl.download_subtitle.assert_called_once()
    adapter2 = _adapter()
    assert adapter2.download(_result(None))
    adapter2._impl.download_subtitle.assert_called_once()
