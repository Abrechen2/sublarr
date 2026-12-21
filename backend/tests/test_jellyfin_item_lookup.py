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


def _folder_server(series_items, episodes):
    server = JellyfinEmbyServer(url="http://emby:8096", api_key="key")
    seen = []

    def get(path, params=None, timeout=None):
        seen.append(params)
        if "ParentId" in params:
            return {"Items": episodes.get(params["ParentId"], [])}
        if params["IncludeItemTypes"] == "Series,Movie":
            return {"Items": series_items.get(params["searchTerm"], [])}
        return {"Items": []}

    server._get = get
    server.seen = seen
    return server


def test_episode_found_through_its_series_folder_when_title_and_stem_miss():
    file = "/media/Anime/Show! Dream Days (2024)/Season 1/Show! Dream Days - S01E03 - ??? WEBDL-1080p.mkv"
    server = _folder_server(
        {"Show! Dream Days": [{"Id": "s1", "Type": "Series"}]},
        {"s1": [{"Id": "e3", "Path": file}, {"Id": "e4", "Path": file.replace("E03", "E04")}]},
    )
    assert server._search_item_by_path(file) == "e3"


def test_movie_with_tagged_file_name_found_through_its_folder():
    file = "/media/Movies/Black Panther (2022)/Black Panther (2022) [Remux-2160p] [imdb-tt1].mkv"
    server = _folder_server({"Black Panther": [{"Id": "m1", "Type": "Movie", "Path": file}]}, {})
    assert server._search_item_by_path(file) == "m1"


def test_folder_lookup_does_not_return_another_file():
    file = "/media/Anime/Show (2024)/Season 1/Show - S01E03 - X WEBDL-1080p.mkv"
    server = _folder_server(
        {"Show": [{"Id": "s1", "Type": "Series"}]},
        {"s1": [{"Id": "e9", "Path": file.replace("E03", "E09")}]},
    )
    assert server._search_item_by_path(file) is None
