"""Jellyfin/Emby path lookup must find episodes whose item name is not the file name."""

from mediaserver.jellyfin import JellyfinEmbyServer

SERIES = "/media/_Anime/_Serien/Show (2024)/Season 3"
FILE = f"{SERIES}/Show (2024) - S03E10 - Two Exceptional Talents WEBDL-1080p.mkv"


def _server(items_by_term):
    server = JellyfinEmbyServer(url="http://emby:8096", api_key="key")
    calls = []

    def get(path, params=None, timeout=None):
        if "Path" in params:
            return {"Items": []}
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
        if "Path" in params:
            return {"Items": []}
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


def test_path_filter_and_mapping_select_exact_item_once():
    from unittest.mock import Mock

    server = JellyfinEmbyServer(url="http://test", api_key="test", path_mapping="/media:/mnt")
    mapped = FILE.replace("/media/", "/mnt/")
    server._get = Mock(
        return_value={"Items": [{"Id": "other", "Path": FILE}, {"Id": "correct", "Path": mapped}]}
    )
    server._post = Mock(return_value={})
    assert server.refresh_item(FILE, library_fallback=False).success
    assert server._get.call_count == 1
    assert server._get.call_args.kwargs["params"]["Path"] == mapped
    assert server._post.call_args.args[0] == "/Items/correct/Refresh"
    server._get.return_value = {"Items": [{"Id": "correct", "Path": mapped}]}
    assert server.get_item_path_by_id("correct") == FILE


def test_never_refresh_a_partial_path_wrong_folder_or_ambiguous_match():
    from unittest.mock import Mock

    for paths in [[FILE + ".bak"], [FILE.replace("/media/", "/archive/")], [None], [FILE, FILE]]:
        server = _server({})
        server._get = Mock(
            return_value={"Items": [{"Id": str(i), "Path": p} for i, p in enumerate(paths)]}
        )
        server._post = Mock()
        assert server.refresh_item(FILE, library_fallback=False).needs_library_refresh
        server._post.assert_not_called()


def test_folder_search_only_enumerates_owning_series():
    root = SERIES.rsplit("/", 1)[0]
    series = [{"Id": str(i), "Type": "Series", "Path": root + str(i)} for i in range(9)]
    series.append({"Id": "right", "Type": "Series", "Path": root})
    server = _folder_server({"Show": series}, {"right": [{"Id": "episode", "Path": FILE}]})
    assert server._search_item_by_path(FILE) == "episode"
    assert [q["ParentId"] for q in server.seen if "ParentId" in q] == ["right"]


def test_playback_rejects_ambiguous_mapping_and_colliding_server_ids():
    from unittest.mock import Mock

    from mediaserver import MediaServerManager

    manager = MediaServerManager()
    a, b = _server({}), _server({})
    a.config["path_mapping"] = "/media:/mnt;/backup:/mnt"
    a._get = Mock(return_value={"Items": [{"Id": "1", "Path": "/mnt/one.mkv"}]})
    assert a.get_item_path_by_id("1") is None
    a.config["path_mapping"] = "/media:/mnt"
    b._get = Mock(return_value={"Items": [{"Id": "1", "Path": "/media/two.mkv"}]})
    manager._instances = {"a": a, "b": b}
    assert manager.get_item_path_from_jellyfin("1") is None


def test_reverse_lookup_rejects_unrelated_or_duplicate_ids():
    server = _server({})
    for ids in (["other"], ["1", "1"]):
        server._get = lambda *a, **kw: {"Items": [{"Id": key, "Path": FILE} for key in ids]}
        assert server.get_item_path_by_id("1") is None
