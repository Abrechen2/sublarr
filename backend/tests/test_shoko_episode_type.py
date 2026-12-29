"""The episode answer of a real Shoko 6.0.1 server (Sublarr#152).

Shoko sends an episode's ``AniDB`` block only when the request asks for it with
``includeDataFrom=AniDB``, and calls a normal episode "Episode" (older servers
"Normal").
"""

import pytest

from metadata.shoko_client import ShokoClient


def _shoko(monkeypatch, episode_type):
    client = ShokoClient("http://shoko.invalid", api_key="k")

    def get(path, params=None, **_):
        episode = {"Name": "The Town Where Everything Began", "IDs": {"ID": 48}}
        if (params or {}).get("includeDataFrom") == "AniDB":
            episode["AniDB"] = {"Type": episode_type, "EpisodeNumber": 13, "AnimeID": 14444}
        return episode

    monkeypatch.setattr(client, "_get", get)
    return client


@pytest.mark.parametrize(
    ("episode_type", "expected"),
    [("Episode", 13), ("Normal", 13), ("Special", None), ("Credits", None)],
)
def test_episode_number_comes_only_from_a_normal_episode(monkeypatch, episode_type, expected):
    client = _shoko(monkeypatch, episode_type)

    assert client._get_anidb_episode_number(48) == expected
