"""NO_PROXY alone is not a proxy: the hub guard must not refuse every host name for it."""

import pytest

from providers.hub.net_guard import outbound_guard, proxy_in_use


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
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


def test_no_proxy_alone_is_no_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "localhost")
    assert proxy_in_use() is False


@pytest.mark.parametrize("var", ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"])
def test_a_proxy_variable_is_a_proxy(monkeypatch, var):
    monkeypatch.setenv(var, "http://proxy.lan:3128")
    assert proxy_in_use() is True


def test_the_guard_policy_follows_it(monkeypatch):
    from providers.hub import net_guard

    monkeypatch.setenv("NO_PROXY", "localhost")
    with outbound_guard("x"):
        assert net_guard._state.policy.via_proxy is False
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.lan:3128")
    with outbound_guard("x"):
        assert net_guard._state.policy.via_proxy is True
