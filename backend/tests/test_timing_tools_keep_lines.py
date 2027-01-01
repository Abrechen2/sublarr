"""A timing change never writes a line to 0-0, where it is never shown again.

VM test of 2.1.1-rc.3: a line at 1-2 s shifted by -2500 ms was saved as 0-0
with HTTP 200, for the whole file and for a chapter range.
"""

import pysubs2
import pytest

SRT = (
    "1\n00:00:01,000 --> 00:00:02,000\nfirst\n\n"
    "2\n00:00:02,000 --> 00:00:04,000\nsecond\n\n"
    "3\n00:00:10,000 --> 00:00:12,000\nthird\n"
)
CHAPTER = {"chapter_range": {"start_ms": 0, "end_ms": 5000}}


@pytest.fixture(params=["srt", "ass"])
def subtitle(request, tmp_path, monkeypatch):
    monkeypatch.setattr("routes.tools._helpers.is_safe_path", lambda p, b: True)
    path = tmp_path / f"ep.de.{request.param}"
    pysubs2.SSAFile.from_string(SRT).save(str(path))
    return path


def _post(client, tool, path, **body):
    return client.post(f"/api/v1/tools/{tool}", json={"file_path": str(path), **body})


def _times(path):
    return [(e.start, e.end) for e in pysubs2.load(str(path))]


@pytest.mark.parametrize(
    ("tool", "body"),
    [
        ("advanced-sync", {"operation": "offset"}),
        ("advanced-sync", {"operation": "offset", **CHAPTER}),
        ("adjust-timing", {}),
    ],
    ids=["offset", "chapter offset", "adjust timing"],
)
def test_lost_lines_are_named_and_nothing_is_written(client, subtitle, tool, body):
    before = subtitle.read_bytes()

    response = _post(client, tool, subtitle, offset_ms=-2500, **body)

    assert response.status_code == 422
    answer = response.get_json()
    assert answer["lost_count"] == 1
    assert answer["lost_lines"] == [{"index": 0, "start": 1000, "end": 2000, "text": "first"}]
    assert subtitle.read_bytes() == before
    assert [p.name for p in subtitle.parent.glob("ep.*")] == [subtitle.name]  # no backup either


@pytest.mark.parametrize("extra", [{}, CHAPTER], ids=["file", "chapter"])
def test_preview_names_the_lost_lines(client, subtitle, extra):
    answer = _post(
        client,
        "advanced-sync",
        subtitle,
        operation="offset",
        offset_ms=-2500,
        preview=True,
        **extra,
    ).get_json()

    assert answer["lost_count"] == 1
    assert answer["lost_lines"][0]["text"] == "first"
    assert all(e["after"]["start"] >= 0 and e["after"]["end"] >= 0 for e in answer["events"])


@pytest.mark.parametrize(
    ("tool", "body"), [("advanced-sync", {"operation": "offset"}), ("adjust-timing", {})]
)
def test_line_that_only_starts_before_zero_is_clamped(client, subtitle, tool, body):
    response = _post(client, tool, subtitle, offset_ms=-1500, **body)

    assert response.status_code == 200
    assert _times(subtitle) == [(0, 500), (500, 2500), (8500, 10500)]


def test_speed_and_framerate_still_work(client, subtitle):
    assert (
        _post(client, "advanced-sync", subtitle, operation="speed", speed_factor=2).status_code
        == 200
    )
    assert _times(subtitle)[0] == (500, 1000)
    response = _post(
        client, "advanced-sync", subtitle, operation="framerate", in_fps=25, out_fps=12.5
    )
    assert response.status_code == 200
    assert _times(subtitle)[0] == (1000, 2000)
