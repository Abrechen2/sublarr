"""Series routes answer for the instance named by ``?instance=`` (Forgejo #69).

Two Sonarr instances share the series id 12; each one has its own files.
"""

from __future__ import annotations

import io
import zipfile
from unittest.mock import MagicMock, patch

import pytest

_SONARR = [
    {"name": "Sonarr 1", "url": "http://s1:8989", "api_key": "k"},
    {"name": "Sonarr 4K", "url": "http://s2:8989", "api_key": "k"},
]
_RADARR = [
    {"name": "R1", "url": "http://r1", "api_key": "k"},
    {"name": "R2", "url": "http://r2", "api_key": "k"},
]


@pytest.fixture
def two_series(client, tmp_path):
    """Series 12 on both instances, each with an episode file and a sidecar of its own."""
    import radarr_client
    import sonarr_client

    sonarr_client.invalidate_client()
    radarr_client.invalidate_client()
    root = {}
    clients = {}
    for name, folder in (("Sonarr 1", "a"), ("Sonarr 4K", "b")):
        series_dir = tmp_path / folder / "Show"
        series_dir.mkdir(parents=True)
        video = series_dir / "ep1.mkv"
        video.write_bytes(b"v")
        (series_dir / f"ep1.{'de' if folder == 'a' else 'fr'}.srt").write_text("1\n")
        c = MagicMock(name=name)
        c.get_episode_files_by_series.return_value = {5: {"path": str(video)}}
        c.get_episodes.return_value = [{"id": 99, "hasFile": True, "episodeFileId": 5}]
        c.get_series_by_id.return_value = {"id": 12, "path": str(series_dir), "title": name}
        clients[name] = c
        root[name] = series_dir

    def fake_get(instance_name=None):
        return clients[instance_name or "Sonarr 1"]

    with (
        patch("config.get_sonarr_instances", return_value=_SONARR),
        patch("config.get_radarr_instances", return_value=_RADARR),
        patch("sonarr_client.get_sonarr_client", side_effect=fake_get),
        patch("config.map_path", side_effect=lambda p: p),
        patch("routes.subtitles.sidecars.map_path", side_effect=lambda p: p),
        patch("routes.subtitles.trash.map_path", side_effect=lambda p: p),
        patch("routes.subtitles.export.map_path", side_effect=lambda p: p),
        patch("routes.nfo.is_safe_path", return_value=True),
        patch("routes.subtitles.export.is_safe_path", return_value=True),
        patch("services.media_ids._sonarr_configured", return_value=True),
    ):
        yield client, clients, root
    sonarr_client.invalidate_client()
    radarr_client.invalidate_client()


def test_sidecar_list_follows_the_instance(two_series):
    client, _, _ = two_series
    own = client.get("/api/v1/library/series/12/subtitles?instance=Sonarr 4K").get_json()
    default = client.get("/api/v1/library/series/12/subtitles").get_json()
    assert [s["language"] for s in own["subtitles"]["99"]] == ["fr"]
    assert [s["language"] for s in default["subtitles"]["99"]] == ["de"]


def test_export_zip_follows_the_instance(two_series):
    client, _, _ = two_series
    resp = client.get("/api/v1/series/12/subtitles/export?instance=Sonarr 4K")
    assert resp.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(resp.data)).namelist()
    assert names == ["ep1.fr.srt"]


def test_batch_delete_touches_only_the_instances_files(two_series):
    client, _, root = two_series
    resp = client.post(
        "/api/v1/library/series/12/subtitles/batch-delete?instance=Sonarr 4K", json={}
    )
    assert resp.status_code == 200
    assert (root["Sonarr 1"] / "ep1.de.srt").exists()
    assert not (root["Sonarr 4K"] / "ep1.fr.srt").exists()


def test_nfo_export_resolves_the_instances_series(two_series):
    from routes.nfo import _get_series_path_for_nfo

    client, clients, root = two_series
    with client.application.test_request_context("/x?instance=Sonarr 4K"):
        assert _get_series_path_for_nfo(12) == str(root["Sonarr 4K"])


def test_batch_extract_uses_the_instances_client(two_series):
    client, clients, _ = two_series
    clients["Sonarr 4K"].get_episode_files_by_series.side_effect = RuntimeError("stop")
    with (
        patch("routes.tracks.submit_background") as submit,
        patch("routes.tracks.emit_event"),
    ):
        client.post("/api/v1/library/series/12/batch-extract-tracks?instance=Sonarr 4K")
        fn, app = submit.call_args[0][:2]
        fn(app)
    clients["Sonarr 4K"].get_episode_files_by_series.assert_called_once_with(12)
    clients["Sonarr 1"].get_episode_files_by_series.assert_not_called()


def test_episode_and_movie_sidecars_follow_the_instance(two_series, tmp_path):
    client, clients, root = two_series
    clients["Sonarr 1"].get_episode_file_path.return_value = str(root["Sonarr 1"] / "ep1.mkv")
    clients["Sonarr 4K"].get_episode_file_path.return_value = str(root["Sonarr 4K"] / "ep1.mkv")
    movies = {}
    for name, lang in (("R1", "de"), ("R2", "fr")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "m.mkv").write_bytes(b"v")
        (folder / f"m.{lang}.srt").write_text("1\n")
        rc = MagicMock(name=name)
        rc.get_movie_by_id.return_value = {"id": 7, "movieFile": {"path": str(folder / "m.mkv")}}
        movies[name] = rc

    with (
        patch("radarr_client.get_radarr_client", side_effect=lambda n=None: movies[n or "R1"]),
        patch("services.movie_video_path._under_media_root", return_value=True),
    ):
        ep = client.get("/api/v1/library/episodes/99/subtitles?instance=Sonarr 4K").get_json()
        mv = client.get("/api/v1/library/movies/7/subtitles?instance=R2").get_json()
        mv_default = client.get("/api/v1/library/movies/7/subtitles").get_json()
    assert [s["language"] for s in ep["subtitles"]] == ["fr"]
    assert [s["language"] for s in mv["subtitles"]] == ["fr"]
    assert [s["language"] for s in mv_default["subtitles"]] == ["de"]


def test_bulk_sync_of_a_series_reads_the_instances_files(two_series):
    client, clients, _ = two_series
    with patch("routes.video_sync._submit_sync") as submit:
        resp = client.post(
            "/api/v1/tools/auto-sync/bulk",
            json={"scope": "series", "series_id": 12, "instance": "Sonarr 4K"},
        )
    assert resp.status_code == 202
    clients["Sonarr 4K"].get_episode_files_by_series.assert_called_with(12)
    clients["Sonarr 1"].get_episode_files_by_series.assert_not_called()
    assert submit.call_count == 1
