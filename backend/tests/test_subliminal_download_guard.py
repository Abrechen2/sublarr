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


class _Recorder:
    """Stands in for outbound_guard and records whether the download ran inside it."""

    def __init__(self):
        self.active = False
        self.entered = 0

    def __call__(self, provider_name, **_):
        recorder = self

        class _Ctx:
            def __enter__(self):
                recorder.active = True
                recorder.entered += 1

            def __exit__(self, *exc):
                recorder.active = False

        return _Ctx()


def test_the_download_runs_inside_the_connection_guard(monkeypatch):
    """A host name that resolves inside the network, or a redirect there, is stopped on connect."""
    _clear_proxy_env(monkeypatch)
    recorder = _Recorder()
    monkeypatch.setattr("providers.subliminal_adapter.outbound_guard", recorder)
    adapter = _adapter()
    seen = []
    adapter._impl.download_subtitle.side_effect = lambda sub: seen.append(recorder.active)
    adapter.download(_result("https://subs.example.org/dl/1"))
    assert seen == [True]


def _clear_proxy_env(monkeypatch):
    for var in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(var, raising=False)


def test_with_a_proxy_for_the_link_the_download_keeps_the_link_check_only(monkeypatch):
    """The guard refuses proxied host names by design; a proxy user must not lose providers."""
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.lan:3128")
    recorder = _Recorder()
    monkeypatch.setattr("providers.subliminal_adapter.outbound_guard", recorder)
    adapter = _adapter()
    adapter.download(_result("https://subs.example.org/dl/1"))
    assert recorder.entered == 0
    adapter._impl.download_subtitle.assert_called_once()
    with pytest.raises(ProviderError):
        adapter.download(_result("http://127.0.0.1/x"))


def test_a_no_proxy_variable_alone_does_not_switch_the_guard_off(monkeypatch):
    """getproxies() reports NO_PROXY as a key; that is no proxy (fail-open otherwise)."""
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("NO_PROXY", "localhost,.lan")
    recorder = _Recorder()
    monkeypatch.setattr("providers.subliminal_adapter.outbound_guard", recorder)
    _adapter().download(_result("https://subs.example.org/dl/1"))
    assert recorder.entered == 1


def test_a_host_the_proxy_is_bypassed_for_stays_guarded(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.lan:3128")
    monkeypatch.setenv("NO_PROXY", "subs.example.org")
    recorder = _Recorder()
    monkeypatch.setattr("providers.subliminal_adapter.outbound_guard", recorder)
    _adapter().download(_result("https://subs.example.org/dl/1"))
    assert recorder.entered == 1
