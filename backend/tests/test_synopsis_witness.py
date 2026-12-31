"""The synopsis witness: a lone sidecar is named by what its dialogue says (#271).

A video whose only subtitle is one downloaded sidecar has no embedded track, no second
language and often no twin, so a file holding another episode of the season passes
every timing check. Sonarr's overview of each episode is a witness of what is said in
it: the sidecar is named when another episode's synopsis fits it far better than its own.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services import language_agreement_audit as audit
from services import synopsis_witness as witness
from services.synopsis_witness import Episode, distinct_words, judge_season

OVERVIEWS = {
    1: "Mara arrives at the lighthouse and meets the keeper Tobin during a storm.",
    2: "Tobin teaches Mara to read the old signal codes while smugglers circle the harbor.",
    3: "A shipwreck washes ashore and Mara finds a locked chest bearing a royal crest.",
    4: "The magistrate questions Tobin about the chest, and Mara hides the crest in the cellar.",
}

#: What each episode's dialogue talks about, beside the lines every episode has.
TOPICS = {
    1: ["lighthouse", "keeper", "storm", "arrives", "meets"],
    2: ["signal", "codes", "smugglers", "harbor", "teaches"],
    3: ["shipwreck", "ashore", "locked", "royal", "bearing"],
    4: ["magistrate", "questions", "cellar", "hides", "about"],
}

FILLER = [
    "Mara, come inside before it gets dark.",
    "Tobin never tells me anything.",
    "I don't know what you mean.",
    "Keep your voice down.",
    "We should go now.",
]


def _dialogue(number: int, extra: tuple[str, ...] = ()) -> list[str]:
    topic = TOPICS[number]
    lines = []
    for i in range(80):
        if i % 4 == 0:
            lines.append(f"Look at the {topic[(i // 4) % len(topic)]} over there.")
        else:
            lines.append(FILLER[i % len(FILLER)])
    lines.extend(extra)
    return lines


def _episodes(videos: dict[int, str]) -> dict[str, Episode]:
    return {v: Episode(1, f"S01E{n:02d}", OVERVIEWS[n]) for n, v in videos.items()}


def _texts(contents: dict[int, list[str]]) -> dict[str, tuple[str, str]]:
    return {f"E{n}": (f"E{n}.en.srt", "\n".join(lines)) for n, lines in contents.items()}


def test_only_the_words_no_other_synopsis_has_describe_an_episode():
    found = distinct_words(OVERVIEWS)
    assert "lighthouse" in found[1] and "smugglers" in found[2]
    for shared in ("mara", "tobin", "the", "chest", "crest"):
        assert all(shared not in words for words in found.values())


def test_the_sidecar_that_reads_like_another_episode_is_named():
    episodes = _episodes({n: f"E{n}" for n in OVERVIEWS})
    texts = _texts({1: _dialogue(1), 2: _dialogue(3), 3: _dialogue(3), 4: _dialogue(4)})
    verdicts, unclear = judge_season(episodes, texts)
    assert unclear == 0
    assert [(v.video, v.episode, v.other_episode) for v in verdicts] == [("E2", "S01E02", "S01E03")]
    assert verdicts[0].other >= witness.RATIO * verdicts[0].own


def test_one_incidental_word_of_another_episode_names_nothing():
    episodes = _episodes({n: f"E{n}" for n in OVERVIEWS})
    mention = ("They say there are smugglers in the harbor.", "Smugglers, again.")
    texts = _texts({n: _dialogue(n, mention if n == 1 else ()) for n in OVERVIEWS})
    assert judge_season(episodes, texts) == ([], 0)


def test_several_sidecars_reading_as_one_episode_are_the_scorer_failing():
    """A recurring guest or place: two files cannot both be the same other episode."""
    episodes = _episodes({n: f"E{n}" for n in OVERVIEWS})
    texts = _texts({1: _dialogue(1), 2: _dialogue(3), 3: _dialogue(3), 4: _dialogue(3)})
    assert judge_season(episodes, texts) == ([], 2)


def test_a_season_whose_synopses_say_too_little_is_not_judged():
    episodes = {
        "E1": Episode(1, "S01E01", "Mara and Tobin."),
        "E2": Episode(1, "S01E02", "Tobin and Mara."),
    }
    texts = _texts({1: _dialogue(1), 2: _dialogue(3)})
    assert judge_season(episodes, texts) == ([], 0)


def _ts(seconds: float) -> str:
    ms = int(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt(lines: list[str]) -> bytes:
    blocks = [
        f"{i + 1}\n{_ts(5 + i * 7)} --> {_ts(7 + i * 7)}\n{line}\n" for i, line in enumerate(lines)
    ]
    return "\n".join(blocks).encode()


@pytest.fixture
def season(app_ctx, tmp_path, monkeypatch):
    """Four episodes, each with one English sidecar and nothing else; E02's is E03's dialogue."""
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    audit.clear_embedded_cache()
    monkeypatch.setattr(audit, "_duration", lambda video: 700.0)
    videos = {}
    for number in OVERVIEWS:
        name = f"Show - S01E{number:02d}"
        video = tmp_path / f"{name}.mkv"
        video.write_bytes(b"x")
        holds = 3 if number == 2 else number
        (tmp_path / f"{name}.en.srt").write_bytes(_srt(_dialogue(holds)))
        now = datetime.now(UTC)
        db.session.add(
            WantedItem(
                item_type="episode",
                title=name,
                file_path=str(video),
                target_language="de",
                status="wanted",
                added_at=now,
                updated_at=now,
            )
        )
        videos[number] = str(video)
    db.session.commit()
    monkeypatch.setattr(
        witness,
        "sonarr_episodes",
        lambda key, listed: {v: e for v, e in _episodes(videos).items() if v in listed},
    )
    return videos


def test_the_audit_names_the_lone_sidecar_of_another_episode(season):
    scan = audit.audit_language_agreement()
    assert [f.culprit for f in scan.findings] == [season[2][: -len(".mkv")] + ".en.srt"]
    finding = scan.findings[0]
    assert finding.evidence == ("synopsis_names_other_episode",)
    assert finding.kind == "wrong_episode_or_content" and finding.source_b == "synopsis"
    assert finding.synopsis["episode"] == "S01E02"
    assert finding.synopsis["other_episode"] == "S01E03"
    assert finding.synopsis["other_video"] == season[3]
    assert finding.synopsis["other"] >= witness.RATIO * finding.synopsis["own"]


def test_the_witness_can_be_left_out(season):
    assert audit.audit_language_agreement(synopsis_check=False).findings == []


def test_without_overviews_nothing_is_named(season, monkeypatch):
    monkeypatch.setattr(witness, "sonarr_episodes", lambda key, listed: {})
    assert audit.audit_language_agreement().findings == []


def test_requeue_takes_the_synopsis_finding_of_the_last_pass(season):
    from flask import current_app

    from services import audit_jobs

    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        audit_jobs.start(audit_jobs.language_agreement, current_app._get_current_object(), {})
    culprit = season[2][: -len(".mkv")] + ".en.srt"
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_findings([(season[2], "en")]) == 1
    requeue.assert_called_once_with([(season[2], "en")])
    assert not os.path.exists(culprit)


def test_requeue_re_reads_the_season(season):
    """The sidecar was replaced by the right one after the last pass: nothing to requeue."""
    from flask import current_app

    from services import audit_jobs

    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        audit_jobs.start(audit_jobs.language_agreement, current_app._get_current_object(), {})
    culprit = season[2][: -len(".mkv")] + ".en.srt"
    with open(culprit, "wb") as fh:
        fh.write(_srt(_dialogue(2)))
    with patch("services.suspect_sidecars.requeue_videos") as requeue:
        assert audit.requeue_findings([(season[2], "en")]) == 0
    requeue.assert_not_called()
