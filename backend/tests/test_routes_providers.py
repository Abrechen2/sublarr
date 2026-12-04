"""HTTP tests for routes/providers.py — list, test, search, stats, enable, cache."""

from unittest.mock import MagicMock, patch

# ---------------------------------------------------------------------------
# GET /api/v1/providers — list providers
# ---------------------------------------------------------------------------


def test_list_providers_returns_list(client, mock_provider_manager):
    mock_provider_manager.get_provider_status.return_value = [
        {"name": "animetosho", "healthy": True, "enabled": True, "initialized": True, "stats": {}},
    ]
    resp = client.get("/api/v1/providers")
    data = resp.get_json()
    assert resp.status_code == 200
    assert "providers" in data
    assert isinstance(data["providers"], list)


def test_list_providers_empty(client, mock_provider_manager):
    mock_provider_manager.get_provider_status.return_value = []
    resp = client.get("/api/v1/providers")
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["providers"] == []


def test_list_providers_multiple(client, mock_provider_manager):
    mock_provider_manager.get_provider_status.return_value = [
        {"name": "animetosho", "healthy": True, "enabled": True, "initialized": True, "stats": {}},
        {
            "name": "opensubtitles",
            "healthy": False,
            "enabled": False,
            "initialized": False,
            "stats": {},
        },
    ]
    resp = client.get("/api/v1/providers")
    data = resp.get_json()
    assert resp.status_code == 200
    assert len(data["providers"]) == 2


# ---------------------------------------------------------------------------
# POST /api/v1/providers/test/<provider_name> — test provider
# ---------------------------------------------------------------------------


def test_test_provider_not_found(client, mock_provider_manager):
    mock_provider_manager._providers = {}
    resp = client.post("/api/v1/providers/test/nonexistent")
    assert resp.status_code == 404
    data = resp.get_json()
    assert "error" in data


def test_test_provider_health_ok(client, mock_provider_manager):
    mock_prov = MagicMock()
    mock_prov.health_check.return_value = (True, "OK")
    mock_prov.session = MagicMock()
    mock_provider_manager._providers = {"animetosho": mock_prov}

    resp = client.post("/api/v1/providers/test/animetosho", json={})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["provider"] == "animetosho"
    assert data["health_check"]["healthy"] is True
    assert data["health_check"]["message"] == "OK"


def test_a_passing_test_clears_an_old_failure_streak(client, mock_provider_manager):
    # Prod 2026-11: Jimaku showed "Error, 48 consecutive failures" next to
    # "Test: OK" — the failures were searches from before its key was set.
    from db.providers import get_provider_stats, update_provider_stats

    with client.application.app_context():
        for _ in range(3):
            update_provider_stats("jimaku", success=False, score=0)
    mock_prov = MagicMock()
    mock_prov.health_check.return_value = (True, "OK")
    mock_prov.session = MagicMock()
    mock_provider_manager._providers = {"jimaku": mock_prov}

    client.post("/api/v1/providers/test/jimaku", json={})

    with client.application.app_context():
        stats = get_provider_stats("jimaku")
    row = stats.get("jimaku", stats)
    assert row["consecutive_failures"] == 0


def test_test_provider_health_fail(client, mock_provider_manager):
    mock_prov = MagicMock()
    mock_prov.health_check.return_value = (False, "Connection refused")
    mock_prov.session = None
    mock_provider_manager._providers = {"opensubtitles": mock_prov}

    resp = client.post("/api/v1/providers/test/opensubtitles", json={})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["health_check"]["healthy"] is False


def test_test_provider_health_raises(client, mock_provider_manager):
    mock_prov = MagicMock()
    mock_prov.health_check.side_effect = RuntimeError("timeout")
    mock_prov.session = None
    mock_provider_manager._providers = {"failing_prov": mock_prov}

    resp = client.post("/api/v1/providers/test/failing_prov", json={})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["health_check"]["healthy"] is False
    assert "timeout" in data["health_check"]["message"]


def test_test_provider_with_search(client, mock_provider_manager):
    from providers.base import SubtitleFormat, SubtitleResult

    mock_result = MagicMock()
    mock_result.filename = "test.de.srt"
    mock_result.language = "de"
    mock_result.format = SubtitleFormat.SRT
    mock_result.score = 80

    mock_prov = MagicMock()
    mock_prov.health_check.return_value = (True, "OK")
    mock_prov.session = MagicMock()
    mock_prov.search.return_value = [mock_result]
    mock_provider_manager._providers = {"animetosho": mock_prov}

    resp = client.post(
        "/api/v1/providers/test/animetosho",
        json={
            "test_search": True,
            "query": {"series_title": "Test Show", "season": 1, "episode": 1, "language": "de"},
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert "search_test" in data
    assert data["search_test"]["success"] is True
    assert data["search_test"]["results_count"] == 1


# ---------------------------------------------------------------------------
# POST /api/v1/providers/search — search providers
# ---------------------------------------------------------------------------


def test_search_providers_returns_results(client, mock_provider_manager):
    from providers.base import SubtitleFormat

    mock_result = MagicMock()
    mock_result.provider_name = "animetosho"
    mock_result.subtitle_id = "abc123"
    mock_result.language = "de"
    mock_result.format = SubtitleFormat.SRT
    mock_result.filename = "show.de.srt"
    mock_result.release_info = "720p"
    mock_result.score = 90
    mock_result.score_breakdown = {}
    mock_result.hearing_impaired = False
    mock_result.matches = set()
    mock_result.forced = False
    mock_result.kind = "full"

    mock_provider_manager.search.return_value = [mock_result]

    resp = client.post(
        "/api/v1/providers/search",
        json={
            "series_title": "Test Show",
            "season": 1,
            "episode": 1,
            "language": "de",
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert "results" in data
    assert data["total"] == 1
    assert data["results"][0]["provider"] == "animetosho"


def test_search_providers_empty_results(client, mock_provider_manager):
    mock_provider_manager.search.return_value = []
    resp = client.post("/api/v1/providers/search", json={"series_title": "Unknown Show"})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["results"] == []
    assert data["total"] == 0


def test_search_providers_with_format_filter(client, mock_provider_manager):
    mock_provider_manager.search.return_value = []
    resp = client.post(
        "/api/v1/providers/search",
        json={"series_title": "Show", "format": "ass"},
    )
    assert resp.status_code == 200


def test_search_providers_invalid_format_ignored(client, mock_provider_manager):
    # Invalid format should be silently ignored (contextlib.suppress)
    mock_provider_manager.search.return_value = []
    resp = client.post(
        "/api/v1/providers/search",
        json={"series_title": "Show", "format": "invalid_fmt"},
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /api/v1/providers/stats — provider statistics
# ---------------------------------------------------------------------------


def test_provider_stats_returns_structure(client, mock_provider_manager):
    with (
        patch("db.providers.get_provider_cache_stats", return_value={"hits": 10, "misses": 5}),
        patch("db.providers.get_provider_download_stats", return_value={"animetosho": 3}),
        patch("db.providers.get_all_provider_stats_enriched", return_value=[]),
    ):
        resp = client.get("/api/v1/providers/stats")
    data = resp.get_json()
    assert resp.status_code == 200
    assert "cache" in data
    assert "downloads" in data
    assert "performance" in data


# ---------------------------------------------------------------------------
# GET /api/v1/providers/health — provider health overview
# ---------------------------------------------------------------------------


def test_provider_health_returns_list(client, mock_provider_manager):
    mock_provider_manager.get_provider_status.return_value = [
        {
            "name": "animetosho",
            "healthy": True,
            "enabled": True,
            "initialized": True,
            "stats": {
                "success_rate": 0.95,
                "avg_response_time_ms": 200,
                "last_response_time_ms": 150,
                "auto_disabled": False,
                "disabled_until": "",
                "consecutive_failures": 0,
                "total_searches": 50,
            },
        }
    ]
    resp = client.get("/api/v1/providers/health")
    data = resp.get_json()
    assert resp.status_code == 200
    assert "providers" in data
    assert len(data["providers"]) == 1
    assert data["providers"][0]["name"] == "animetosho"
    assert "success_rate" in data["providers"][0]


# ---------------------------------------------------------------------------
# POST /api/v1/providers/<name>/enable — re-enable provider
# ---------------------------------------------------------------------------


def test_enable_provider_not_disabled(client):
    with patch("db.providers.is_provider_auto_disabled", return_value=False):
        resp = client.post("/api/v1/providers/animetosho/enable")
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["status"] == "already_enabled"


def test_enable_provider_was_disabled(client):
    with (
        patch("db.providers.is_provider_auto_disabled", return_value=True),
        patch("db.providers.clear_auto_disable") as mock_clear,
    ):
        resp = client.post("/api/v1/providers/animetosho/enable")
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["status"] == "enabled"
    mock_clear.assert_called_once_with("animetosho")


# ---------------------------------------------------------------------------
# POST /api/v1/providers/cache/clear — clear provider cache
# ---------------------------------------------------------------------------


def test_clear_cache_all(client):
    with patch("db.providers.clear_provider_cache") as mock_clear:
        resp = client.post("/api/v1/providers/cache/clear", json={})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["status"] == "cleared"
    assert data["provider"] == "all"
    mock_clear.assert_called_once_with(None)


def test_clear_cache_specific_provider(client):
    with patch("db.providers.clear_provider_cache") as mock_clear:
        resp = client.post("/api/v1/providers/cache/clear", json={"provider_name": "animetosho"})
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["provider"] == "animetosho"
    mock_clear.assert_called_once_with("animetosho")


# ---------------------------------------------------------------------------
# POST /api/v1/providers/test/<name> with test_download (#185)
# ---------------------------------------------------------------------------


def _searchable_provider(results):
    prov = MagicMock()
    prov.health_check.return_value = (True, "OK")
    prov.session = MagicMock()
    prov.search.return_value = results
    return prov


def _result(filename="Show.S01E01.en.srt"):
    from providers.base import SubtitleFormat, SubtitleResult

    r = SubtitleResult(
        provider_name="opensubtitles",
        subtitle_id="1",
        language="en",
        filename=filename,
        format=SubtitleFormat.SRT,
    )
    r.score = 90
    return r


def test_download_test_exercises_the_download_path(client, mock_provider_manager):
    """A search-only test shows green while the download path is dead.

    That asymmetry is real — an OpenSubtitles token expires after 24h while
    search keeps working on the API key alone — so a provider test that only
    searches cannot answer the question people run it to answer.
    """
    prov = _searchable_provider([_result()])
    prov.download.return_value = b"1\n00:00:01,000 --> 00:00:02,000\nhi\n"
    mock_provider_manager._providers = {"opensubtitles": prov}

    resp = client.post(
        "/api/v1/providers/test/opensubtitles",
        json={"test_search": True, "test_download": True, "query": {"title": "Test"}},
    )

    data = resp.get_json()
    assert resp.status_code == 200
    assert data["download_test"]["success"] is True
    assert data["download_test"]["bytes"] > 0
    assert prov.download.call_count == 1


def test_download_test_reports_an_expired_token_distinctly(client, mock_provider_manager):
    """The 401-after-24h case must be named, not folded into "failed"."""
    from providers.base import ProviderAuthError

    prov = _searchable_provider([_result()])
    prov.download.side_effect = ProviderAuthError(
        "Authentication failed: HTTP 401", status_code=401
    )
    mock_provider_manager._providers = {"opensubtitles": prov}

    resp = client.post(
        "/api/v1/providers/test/opensubtitles",
        json={"test_search": True, "test_download": True},
    )

    data = resp.get_json()
    assert data["download_test"]["success"] is False
    assert data["download_test"]["error"] == "authentication_failed"


def test_download_test_says_so_when_the_search_found_nothing(client, mock_provider_manager):
    """No result is not a download failure — reporting it as one would send
    someone hunting credentials over an empty search."""
    prov = _searchable_provider([])
    mock_provider_manager._providers = {"opensubtitles": prov}

    resp = client.post(
        "/api/v1/providers/test/opensubtitles",
        json={"test_search": True, "test_download": True},
    )

    data = resp.get_json()
    assert data["download_test"]["success"] is False
    assert data["download_test"]["error"] == "no_results_to_download"
    assert prov.download.call_count == 0


def test_download_test_writes_no_history(client, mock_provider_manager):
    """The test must not look like a real download afterwards: it would inflate
    the very counters an operator reads to judge whether downloads work."""
    prov = _searchable_provider([_result()])
    prov.download.return_value = b"payload"
    mock_provider_manager._providers = {"opensubtitles": prov}

    with patch("db.providers.record_download") as recorded:
        client.post(
            "/api/v1/providers/test/opensubtitles",
            json={"test_search": True, "test_download": True},
        )

    assert recorded.call_count == 0


def test_search_refuses_a_file_path_outside_the_media_library(client, mock_provider_manager):
    """The providers hash and probe that file; a path outside the library is no media file."""
    resp = client.post(
        "/api/v1/providers/search",
        json={"series_title": "Show", "file_path": "/etc/passwd", "language": "de"},
    )
    assert resp.status_code == 403
    mock_provider_manager.search.assert_not_called()


def test_search_maps_a_path_as_sonarr_reports_it(
    client, mock_provider_manager, tmp_path, monkeypatch
):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    local = tmp_path / "tv"
    local.mkdir()
    video = local / "Ep.mkv"
    video.write_bytes(b"x")
    client.put("/api/v1/config", json={"path_mapping": f"/data/tv={local}"})
    mock_provider_manager.search.return_value = []
    resp = client.post(
        "/api/v1/providers/search",
        json={"series_title": "Show", "file_path": "/data/tv/Ep.mkv", "language": "de"},
    )
    assert resp.status_code == 200
    assert mock_provider_manager.search.call_args.args[0].file_path == str(video)
