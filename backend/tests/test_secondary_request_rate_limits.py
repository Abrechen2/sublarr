"""A rate limit on a secondary request must not read as "no results" (#140)."""

import importlib
from unittest.mock import MagicMock

import pytest

from providers.base import ProviderRateLimitError, SubtitleResult, VideoQuery


def _limited_session():
    session = MagicMock()
    session.get.side_effect = ProviderRateLimitError("429", retry_after=60)
    return session


def _provider(module, cls):
    provider = getattr(importlib.import_module(f"providers.{module}"), cls)()
    provider.session = _limited_session()
    return provider


def test_animetosho_download():
    provider = _provider("animetosho", "AnimeToshoProvider")
    result = SubtitleResult(
        provider_name="animetosho",
        subtitle_id="1:2",
        language="en",
        download_url="https://animetosho.org/storage/attach/00000002/2.xz",
    )

    with pytest.raises(ProviderRateLimitError):
        provider.download(result)


@pytest.mark.parametrize(
    ("module", "cls", "method", "arg"),
    [
        ("animetosho", "AnimeToshoProvider", "_fetch_torrent_detail", 1),
        ("subf2m", "Subf2mProvider", "_get_download_url", "https://example.invalid/s"),
        ("turkcealtyazi", "TurkcealtyaziProvider", "_get_download_url", "https://x.invalid/s"),
        ("legendasdivx", "LegendasDivxProvider", "_resolve_download_url", "https://x.invalid/s"),
        ("titlovi", "TitloviProvider", "_fetch_all_pages", {}),
        ("customapi", "CustomApiProvider", "search", VideoQuery(title="T", languages=["en"])),
    ],
)
def test_swallowed_rate_limits(monkeypatch, module, cls, method, arg):
    mod = importlib.import_module(f"providers.{module}")
    monkeypatch.setattr(mod, "_HAS_BS4", True, raising=False)
    provider = _provider(module, cls)
    if module == "customapi":
        provider._base = provider._search_path = "x"
        monkeypatch.setattr(provider, "_build_params", lambda query: {})

    with pytest.raises(ProviderRateLimitError):
        getattr(provider, method)(arg)


def test_subsdump_search():
    provider = _provider("subsdump", "SubsDumpProvider")
    provider._session = _limited_session()
    provider._base = "https://example.invalid/api/v1"

    with pytest.raises(ProviderRateLimitError):
        provider.search(VideoQuery(title="T", imdb_id="tt1", languages=["en"]))
