from unittest.mock import Mock

import pytest

from providers.base import ProviderAuthError, ProviderError, ProviderRateLimitError, VideoQuery


@pytest.mark.parametrize(
    "provider,method,args",
    [
        ("addic7ed.Addic7edProvider", "_search_shows", ("Example",)),
        ("betaseries.BetaSeriesProvider", "_search_show", ("Example",)),
        ("jimaku.JimakuProvider", "_get_entry_files", (1, VideoQuery(title="Example"))),
        (
            "kitsunekko.KitsunekkoProvider",
            "_search_directory",
            ("Example", VideoQuery(title="Example")),
        ),
        (
            "legendasdivx.LegendasDivxProvider",
            "search",
            (VideoQuery(title="Example", languages=["pt"]),),
        ),
        ("napisy24.Napisy24Provider", "_check_sub", ({"fh": "123"},)),
        ("subf2m.Subf2mProvider", "_search_titles", ("Example",)),
        ("titrari.TitrariProvider", "search", (VideoQuery(title="Example", languages=["ro"]),)),
        (
            "turkcealtyazi.TurkcealtyaziProvider",
            "search",
            (VideoQuery(title="Example", languages=["tr"]),),
        ),
        (
            "yifysubtitles.YifySubtitlesProvider",
            "search",
            (VideoQuery(title="Example", imdb_id="tt1234567"),),
        ),
        ("zimuku.ZimukuProvider", "_search_titles", ("Example",)),
    ],
)
@pytest.mark.parametrize(
    "status,error", [(503, ProviderError), (429, ProviderRateLimitError), (401, ProviderAuthError)]
)
def test_endpoint_error_is_not_a_search_miss(provider, method, args, status, error):
    from importlib import import_module

    module, cls = provider.split(".")
    service = getattr(import_module("providers." + module), cls)()
    service.session = Mock()
    service._logged_in = True
    service._ensure_authenticated = Mock()
    response = Mock(status_code=status, headers={}, url="https://example.test")
    service.session.get.return_value = response
    service.session.post.return_value = response
    with pytest.raises(error):
        getattr(service, method)(*args)
