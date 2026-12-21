"""Jellyfin/Emby path lookup must find episodes whose item name is not the file name."""

from mediaserver.jellyfin import JellyfinEmbyServer

SERIES = "/media/_Anime/_Serien/Show (2024)/Season 3"
FILE = f"{SERIES}/Show (2024) - S03E10 - Two Exceptional Talents WEBDL-1080p.mkv"


def _server(items_by_term):
    server = JellyfinEmbyServer(url="http://emby:8096", api_key="key")
    calls = []

    def get(path, params=None, timeout=None):
        calls.append(params["searchTerm"])
        return {"Items": items_by_term.get(params["searchTerm"], [])}

    server._get = get
    server.calls = calls
    return server


def test_episode_found_by_its_title_when_the_file_name_finds_nothing():
    server = _server({"Two Exceptional Talents": [{"Id": "42", "Path": FILE}]})
    assert server._search_item_by_path(FILE) == "42"


def test_title_match_requires_the_same_file():
    other = FILE.replace("S03E10", "S02E10")
    server = _server({"Two Exceptional Talents": [{"Id": "7", "Path": other}]})
    assert server._search_item_by_path(FILE) is None


def test_movie_named_like_its_file_is_still_found_first():
    movie = "/media/Movies/Heat (1995)/Heat (1995) WEBDL-1080p.mkv"
    server = _server({"Heat (1995) WEBDL-1080p": [{"Id": "9", "Path": movie}]})
    assert server._search_item_by_path(movie) == "9"
    assert server.calls == ["Heat (1995) WEBDL-1080p"]
