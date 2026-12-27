"""Without a configured registry the marketplace is empty, not broken."""

from unittest.mock import patch

from services.marketplace import PluginMarketplace


def test_no_default_registry_is_an_empty_list_without_a_request():
    with patch("services.marketplace.get_with_checked_redirects") as get:
        market = PluginMarketplace()
        assert market.registry_url == ""
        assert market.list_plugins() == []
        assert market.get_plugin_info("anything") is None
    get.assert_not_called()


def test_browse_route_answers_with_an_empty_list(client, monkeypatch):
    import routes.marketplace as marketplace

    monkeypatch.setattr(marketplace, "_marketplace", None)
    response = client.get("/api/v1/marketplace/plugins")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["plugins"] == []
