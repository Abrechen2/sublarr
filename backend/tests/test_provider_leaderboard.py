"""Provider ranking built from the download history (Forgejo #7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.models.providers import SubtitleDownload
from extensions import db
from services.provider_leaderboard import build_leaderboard


def _row(provider, video, lang="de", *, score=100, fmt="srt", days_ago=1, source="provider"):
    db.session.add(
        SubtitleDownload(
            provider_name=provider,
            subtitle_id=f"{provider}-{video}-{lang}-{days_ago}",
            language=lang,
            format=fmt,
            file_path=f"/media/{video}.mkv",
            score=score,
            source=source,
            subtitle_type="full",
            downloaded_at=datetime.now(UTC) - timedelta(days=days_ago, hours=0),
        )
    )
    db.session.commit()


@pytest.fixture
def history(app_ctx):
    # A saved three videos, B later replaced one of them (upgrade)
    _row("alpha", "v1", score=120, fmt="ass", days_ago=10)
    _row("alpha", "v2", score=100, days_ago=9)
    _row("alpha", "v3", score=80, days_ago=8)
    _row("beta", "v3", score=140, fmt="ass", days_ago=2)
    # outside the window, and not from a provider
    _row("alpha", "v9", score=100, days_ago=400)
    _row("whisper-thing", "v7", source="whisper", days_ago=1)
    _row("manual-thing", "v8", source="manual", days_ago=1)
    return app_ctx


def _by_name(board):
    return {entry["provider"]: entry for entry in board}


def test_counts_downloads_and_the_ones_still_in_use(history):
    board = _by_name(build_leaderboard(days=90))
    assert board["alpha"]["downloads"] == 3
    assert board["alpha"]["in_use"] == 2  # v3 was replaced by beta
    assert board["beta"]["downloads"] == 1
    assert board["beta"]["in_use"] == 1


def test_only_provider_downloads_inside_the_window_count(history):
    board = _by_name(build_leaderboard(days=90))
    assert "whisper-thing" not in board and "manual-thing" not in board
    assert board["alpha"]["downloads"] == 3  # the 400-day-old row is out


def test_average_score_and_ass_share_are_taken_from_what_is_in_use(history):
    alpha = _by_name(build_leaderboard(days=90))["alpha"]
    assert alpha["avg_score"] == 110.0  # v1 (120) and v2 (100)
    assert alpha["ass_share"] == 0.5


def test_a_wider_window_includes_older_rows(history):
    assert _by_name(build_leaderboard(days=500))["alpha"]["downloads"] == 4


def test_ranked_by_what_is_in_use_then_score(history):
    names = [entry["provider"] for entry in build_leaderboard(days=90)]
    assert names == ["alpha", "beta"]
    assert [e["rank"] for e in build_leaderboard(days=90)] == [1, 2]


def test_an_empty_history_is_an_empty_board(app_ctx):
    assert build_leaderboard(days=30) == []


def test_the_route(history):
    client = history.test_client()
    body = client.get("/api/v1/providers/leaderboard?days=90").get_json()
    assert [e["provider"] for e in body["providers"]] == ["alpha", "beta"]
    assert body["days"] == 90
    assert client.get("/api/v1/providers/leaderboard?days=abc").status_code == 400


def test_a_later_manual_subtitle_takes_the_download_out_of_use(app_ctx):
    _row("alpha", "m1", days_ago=5)
    _row("manual-thing", "m1", source="manual", days_ago=1)
    alpha = _by_name(build_leaderboard(days=90))["alpha"]
    assert (alpha["downloads"], alpha["in_use"]) == (1, 0)
