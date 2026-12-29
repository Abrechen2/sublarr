"""Shoko 5.x and 6 call a normal episode "Episode", older servers "Normal"."""

import pytest

from metadata.shoko_client import ShokoClient


@pytest.mark.parametrize(
    ("episode_type", "expected"),
    [("Episode", 13), ("Normal", 13), ("Special", None), ("Credits", None)],
)
def test_absolute_number_comes_only_from_a_normal_episode(monkeypatch, episode_type, expected):
    client = ShokoClient("http://shoko.invalid", api_key="k")
    episode = {"AniDB": {"Type": episode_type, "EpisodeNumber": 13}}
    monkeypatch.setattr(client, "_get", lambda *a, **k: episode)

    assert client._get_anidb_episode_number(1) == expected
