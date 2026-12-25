from unittest.mock import patch

import pytest

from routes.translate._helpers import _build_arr_context as direct
from translator.providers import _build_video_query, _search_providers_for_source_sub
from translator.search_metadata import usable
from wanted_search.process import _build_arr_context as wanted


@pytest.mark.parametrize("build", [wanted, direct])
def test_query_retains_identity_when_sonarr_unavailable(build):
    item = dict(
        sonarr_series_id=34,
        sonarr_episode_id=45,
        instance_name="second",
        title="Another show",
        series_title="Example",
        season=0,
        episode=4,
        imdb_id="tt1234567",
        anilist_id=23,
        info_url="https://invalid.example",
    )
    with patch("sonarr_client.get_sonarr_client", return_value=None) as get_client:
        query = _build_video_query("/media/123.mkv", build(item))
    get_client.assert_called_once_with(instance_name="second")
    assert (query.series_title, query.season, query.episode) == ("Example", 0, 4)
    assert (query.imdb_id, query.anilist_id) == ("tt1234567", 23)
    assert usable(query) and query.full_only and not query.info_url


def test_legacy_job_falls_back_to_filename():
    with patch("sonarr_client.get_sonarr_client", return_value=None):
        q = _build_video_query(
            "/media/Example - S02E03 - Hello.mkv", dict(sonarr_series_id=12, sonarr_episode_id=18)
        )
    assert (q.series_title, q.season, q.episode) == ("Example", 2, 3)


def test_real_wanted_label_and_richer_metadata():
    data = dict(
        id=10,
        item_type="episode",
        title="Example — S02E08 [DE]",
        season_episode="S02E08",
        sonarr_episode_id=17,
        sonarr_series_id=22,
    )
    ctx = wanted(data)
    assert (ctx["series_title"], ctx["season"], ctx["episode"]) == ("Example", 2, 8)
    with patch("sonarr_client.get_sonarr_client") as get_client:
        get_client.return_value.get_episode_metadata.return_value = dict(
            series_title="Example TV", season=2, episode=8, tvdb_id=42
        )
        q = _build_video_query("/media/abc.mkv", ctx)
    assert q.tvdb_id == 42 and q.series_title == "Example TV"


def test_no_query_for_incomplete_series():
    with patch("providers.get_provider_manager") as manager:
        assert _search_providers_for_source_sub(
            "/media/unknown.mkv", dict(series_title="Example", season=1)
        ) == (None, None, 0, None)
    manager.return_value.search_and_download_best.assert_not_called()


def test_movie_does_not_inherit_display_suffix():
    q = _build_video_query(
        "/media/internal.mkv", wanted(dict(item_type="movie", title="Example [DE]", year=2020))
    )
    assert q.title == "Example" and q.year == 2020 and q.is_movie


def test_format_priority_keeps_srt_fallback_in_same_search():
    from unittest.mock import MagicMock

    from providers.base import SubtitleFormat
    from providers.download_manager import search_and_download_best

    srt = MagicMock(format=SubtitleFormat.SRT, provider_name="first", score=90)
    ass = MagicMock(format=SubtitleFormat.ASS, provider_name="second", score=80)
    search = MagicMock(return_value=[srt, ass])
    download = MagicMock(side_effect=[None, b"content"])
    with patch("providers.reranker.apply_auto_reranking"):
        result = search_and_download_best(
            search, download, MagicMock(), "query", preferred_format=SubtitleFormat.ASS
        )
    assert result is srt
    search.assert_called_once()
    assert [a.args[0] for a in download.call_args_list] == [ass, srt]


def test_direct_movie_uses_selected_radarr_instance():
    with patch("radarr_client.get_radarr_client") as get_client:
        get_client.return_value.get_movie_metadata.return_value = dict(
            title="Movie", year=2020, tmdb_id=89
        )
        ctx = direct(dict(radarr_movie_id=10, instance_name="films"))
        query = _build_video_query("/media/other.mkv", ctx)
    get_client.assert_called_once_with(instance_name="films")
    assert query.title == "Movie" and query.tmdb_id == 89 and query.is_movie


def test_restricted_query_preserves_profile():
    q = _build_video_query(
        "/media/Film.mkv", dict(title="Film", allowed_providers=["subdl"], scoring_preset="anime")
    )
    assert q.allowed_providers == ["subdl"] and q.scoring_preset == "anime"


@pytest.mark.parametrize(
    ("title", "language", "expected"),
    [
        ("Example [Extended]", "de", "Example [Extended]"),
        ("Example [Extended] [PT-BR]", "pt-BR", "Example [Extended]"),
        ("Example [US]", "de", "Example [US]"),
        ("Example [EN]", "de", "Example [EN]"),
        ("Example [Final Cut]", None, "Example [Final Cut]"),
        ("Example [DE]", None, "Example"),
    ],
)
def test_preserve_movie_title_except_scanner_label(title, language, expected):
    assert (
        wanted(dict(item_type="movie", title=title, target_language=language))["title"] == expected
    )
