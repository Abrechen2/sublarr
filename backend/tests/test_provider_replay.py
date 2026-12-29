"""Adapter contract of the two providers that failed most often (Forgejo #143).

One real response each, recorded by ``tools/provider_replay.py`` and replayed
here without the network. A request the recording does not hold fails the test,
so a changed query is caught as well as a changed parser.
"""

from unittest.mock import patch

import pytest

from providers import animetosho
from providers.base import SubtitleFormat
from tools import provider_replay as replay

FIXTURES = sorted(replay.FIXTURE_DIR.glob("*.json"))


def test_animetosho_search_contract():
    recording = replay.Replay("animetosho")
    provider = animetosho.AnimeToshoProvider()
    provider.session = recording

    with patch.object(animetosho, "MAX_DETAIL_CALLS", replay.ANIMETOSHO_DETAIL_CALLS):
        results = provider.search(replay.QUERIES["animetosho"])

    assert recording.unrecorded == []
    assert len(recording.requested) == 3  # the feed and two torrent details
    assert results
    for result in results:
        assert result.provider_name == "animetosho"
        assert result.language == "en"
        assert result.format in (SubtitleFormat.ASS, SubtitleFormat.SRT, SubtitleFormat.SSA)
        assert result.download_url.startswith("https://storage.animetosho.")
        entry_id, _, attach_id = result.subtitle_id.partition(":")
        assert entry_id.isdigit() and attach_id.isdigit()
        assert {"series", "episode"} <= result.matches
        assert result.release_info


def test_supersubtitles_search_and_season_pack_download_contract():
    recording = replay.Replay("supersubtitles")
    provider = replay.build_supersubtitles()

    with recording.urlopen():
        results = provider.search(replay.QUERIES["supersubtitles"])
        assert results
        result = replay.pick_download(results)
        content = provider.download(result)

    assert recording.unrecorded == []
    assert result.provider_name == "supersubtitles"
    assert result.language == "hu"
    assert {"series", "season", "episode"} <= result.matches
    # The recording is a whole-season ZIP: the wanted episode must be picked.
    assert "S02E02" in result.filename
    assert result.format is SubtitleFormat.SRT
    assert content == replay.SYNTHETIC_SUBTITLE


def test_replay_refuses_an_unrecorded_request():
    recording = replay.Replay("animetosho")

    with pytest.raises(LookupError):
        recording.get(animetosho.FEED_API, params={"q": "something else"})


def test_both_providers_are_recorded():
    assert [path.stem for path in FIXTURES] == ["animetosho", "supersubtitles"]


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_recording_holds_no_secret_or_personal_data(path):
    assert replay.find_leaks(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "leak",
    [
        '{"url": "https://example.invalid/api?apikey=0123456789abcdef"}',
        '{"api_key": "0123456789abcdef"}',
        '{"headers": {"Set-Cookie": "PHPSESSID=abc"}}',
        '{"Authorization": "Bearer abcdefghijkl"}',
        '{"uploader": "somebody"}',
        '{"interactions": [{"json": {"0": {"feltolto": "somebody"}}}]}',
        '{"note": "somebody@example.org"}',
        '{"url": "http://192.168.1.20/x"}',
        '{"path": "/home/somebody/subs.srt"}',
        '{"link": "magnet:?xt=urn:btih:abc&tr=https://tracker.invalid/passkey"}',
    ],
)
def test_the_guard_catches_a_leak(leak):
    assert replay.find_leaks(leak)


def test_the_recorder_strips_what_the_guard_looks_for():
    entry = replay._interaction(
        "https://me:hunter2@example.invalid/a?apikey=0123456789abcdef&q=show",
        200,
        b'{"uploader": "somebody", "note": "somebody@example.org at 10.0.0.5"}',
    )

    assert entry["url"] == "https://example.invalid/a?apikey=REDACTED&q=show"
    assert entry["json"] == {"uploader": "REDACTED", "note": "REDACTED at REDACTED"}


def test_a_recorded_archive_keeps_its_names_and_none_of_its_text():
    import io
    import zipfile

    source = io.BytesIO()
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("Show.S01E01.srt", "somebody else's dialogue")

    with zipfile.ZipFile(io.BytesIO(replay.synthetic_download(source.getvalue()))) as archive:
        assert archive.namelist() == ["Show.S01E01.srt"]
        assert archive.read("Show.S01E01.srt") == replay.SYNTHETIC_SUBTITLE
