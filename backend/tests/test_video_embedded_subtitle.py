"""The player can read a subtitle track that lives inside the video container."""

from __future__ import annotations

from unittest.mock import patch

import pytest

URL = "/api/v1/video/embedded-subtitle"


@pytest.fixture
def video(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    monkeypatch.setattr(get_settings(), "config_dir", str(tmp_path / "cfg"), raising=False)
    path = tmp_path / "Show - S01E01.mkv"
    path.write_bytes(b"x" * 32)
    return str(path)


def _streams(*codecs):
    return {"streams": [{"codec_type": "subtitle", "codec_name": c} for c in codecs]}


def _fake_extract(text):
    def run(_video, info, out):
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)

    return run


def test_an_embedded_ass_track_is_served_as_text(app_ctx, video):
    with (
        patch("ass_probe.get_media_streams", return_value=_streams("subrip", "ass")),
        patch("ass_probe.extract_subtitle_stream", side_effect=_fake_extract("[Script Info]\n")),
    ):
        resp = app_ctx.test_client().get(URL, query_string={"file_path": video, "sub_index": 1})
    assert resp.status_code == 200
    assert resp.headers["X-Subtitle-Format"] == "ass"
    assert resp.get_data(as_text=True).startswith("[Script Info]")


def test_the_second_request_comes_from_the_cache(app_ctx, video):
    with (
        patch("ass_probe.get_media_streams", return_value=_streams("subrip")),
        patch(
            "ass_probe.extract_subtitle_stream",
            side_effect=_fake_extract("1\n00:00:01,000 --> 00:00:02,000\nHi\n"),
        ) as extract,
    ):
        client = app_ctx.test_client()
        client.get(URL, query_string={"file_path": video, "sub_index": 0})
        client.get(URL, query_string={"file_path": video, "sub_index": 0})
    assert extract.call_count == 1


def test_a_bitmap_track_has_no_text(app_ctx, video):
    with patch("ass_probe.get_media_streams", return_value=_streams("hdmv_pgs_subtitle")):
        resp = app_ctx.test_client().get(URL, query_string={"file_path": video, "sub_index": 0})
    assert resp.status_code == 415


def test_an_unknown_track_is_404_and_a_foreign_path_403(app_ctx, video):
    client = app_ctx.test_client()
    with patch("ass_probe.get_media_streams", return_value=_streams("subrip")):
        assert client.get(URL, query_string={"file_path": video, "sub_index": 5}).status_code == 404
    assert (
        client.get(URL, query_string={"file_path": "/etc/passwd", "sub_index": 0}).status_code
        == 403
    )
    assert client.get(URL, query_string={"file_path": video, "sub_index": "x"}).status_code == 400
