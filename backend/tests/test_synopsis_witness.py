"""The episode synopsis as a content witness for a lone sidecar (GitHub #271)."""

from services.language_agreement_audit import _evidence_for, requeue_findings
from services.synopsis_witness import (
    MIN_UNIQUE_WORDS,
    SynopsisWitness,
    judge_season,
    read_sidecar,
    score_episodes,
    unique_words,
)

OVERVIEWS = {
    1: "Marcus discovers a hidden lighthouse and meets the stranded sailor Elena. "
    "A storm forces them to shelter inside while the lantern keeper vanishes mysteriously.",
    2: "Detective Harlow investigates the stolen violin at the carnival. "
    "The ringmaster hides a forged ticket and the acrobat confesses everything at midnight.",
    3: "Professor Okafor decodes the ancient manuscript inside the monastery library. "
    "A rival scholar sabotages the telescope and the abbot reveals the buried treasure.",
}
LINES = {
    1: [
        "Marcus, look at the lighthouse over there.",
        "Elena, the sailor, is stranded on the rocks.",
        "The storm is coming, we must shelter inside.",
        "The lantern keeper has vanished mysteriously.",
        "I have never seen such a hidden place.",
        "Stay close to me, it is dark.",
    ],
    2: [
        "Detective Harlow, the violin was stolen at the carnival.",
        "The ringmaster hides a forged ticket in his coat.",
        "The acrobat confesses everything at midnight.",
        "Who else was there tonight?",
        "Nobody saw anything, I swear.",
        "Let us investigate the tent again.",
    ],
    3: [
        "Professor Okafor decodes the ancient manuscript.",
        "The monastery library holds the answer.",
        "A rival scholar sabotages the telescope again.",
        "The abbot reveals the buried treasure to us.",
        "This is impossible, nobody knew.",
        "We must hurry before they return.",
    ],
}


def test_unique_words_leave_out_what_another_episode_uses():
    sets = unique_words({1: "red apple pie", 2: "green apple tart"})
    assert sets[1] == {"red", "pie"} and sets[2] == {"green", "tart"}


def test_a_sidecar_scores_highest_for_the_episode_it_says():
    words = unique_words(OVERVIEWS)
    scores = score_episodes(LINES[2], words)
    assert scores[2] > 0 and scores[1] == 0 and scores[3] == 0


def test_a_sidecar_of_another_episode_is_named():
    reading = read_sidecar(1, LINES[2], unique_words(OVERVIEWS))
    assert reading is not None and reading.episode == 2
    assert reading.other_score >= 2 * reading.own_score


def test_a_sidecar_of_its_own_episode_is_left_alone():
    assert read_sidecar(2, LINES[2], unique_words(OVERVIEWS)) is None


def test_one_shared_common_word_cannot_decide():
    lines = ["The storm is loud tonight.", "Nothing else matters now.", "Come inside please."]
    assert read_sidecar(2, lines, unique_words(OVERVIEWS)) is None


def test_an_episode_with_a_thin_synopsis_is_never_judged():
    thin = {**OVERVIEWS, 1: "Marcus arrives."}
    assert len(unique_words(thin)[1]) < MIN_UNIQUE_WORDS
    assert read_sidecar(1, LINES[2], unique_words(thin)) is None


def test_two_different_sidecars_that_read_as_the_same_episode_mean_the_scorer_failed():
    edition = [*LINES[3], "A line only this edition has."]
    assert judge_season({"a": (1, LINES[3]), "b": (2, edition)}, OVERVIEWS) == {}


def test_identical_copies_are_one_piece_of_evidence_not_a_failed_scorer():
    found = judge_season({"a": (1, LINES[3]), "b": (2, LINES[3])}, OVERVIEWS)
    assert set(found) == {"a", "b"} and {r.episode for r in found.values()} == {3}


def test_a_file_of_the_season_before_reads_as_its_episode():
    # Season 2's overviews plus season 1's: a season 1 episode 3 file in season 2.
    overviews = {(2, 1): OVERVIEWS[1], (2, 2): OVERVIEWS[2], (1, 3): OVERVIEWS[3]}
    overviews[(2, 3)] = (
        "A flooded tunnel traps the engineer beneath the old bridge while rescuers "
        "dig through rubble and the mayor argues about the budget."
    )
    sidecars = {"x": ((2, 3), LINES[3]), "y": ((2, 1), LINES[1])}
    found = judge_season(sidecars, overviews)
    assert set(found) == {"x"} and found["x"].episode == (1, 3)


def test_one_misnumbered_sidecar_is_a_finding():
    found = judge_season({"e1": (1, LINES[1]), "e2": (2, LINES[3]), "e3": (3, LINES[3])}, OVERVIEWS)
    # Episodes 2 and 3 hold E3's dialogue: E2 reads like E3, E3 is itself.
    assert set(found) == {"e2"} and found["e2"].episode == 3


def test_two_editions_of_one_episode_are_judged_each_on_its_own_file():
    found = judge_season({"cut": (2, LINES[2]), "other": (2, LINES[3])}, OVERVIEWS)
    assert set(found) == {"other"}


# ── through the audit ────────────────────────────────────────


class _Overviews:
    def __init__(self, overviews):
        self.overviews = overviews

    def season_overviews(self, video, season):
        return self.overviews


def _write(folder, number, lines, season=1):
    video = folder / f"Show - S0{season}E0{number}.mkv"
    video.touch()
    cues = "".join(
        f"Dialogue: 0,0:{(i * 4) // 60:02d}:{(i * 4) % 60:02d}.00,"
        f"0:{(i * 4 + 2) // 60:02d}:{(i * 4 + 2) % 60:02d}.00,Default,,0,0,0,,{text}\n"
        for i, text in enumerate(lines * 14)
    )
    (folder / f"Show - S0{season}E0{number}.en.ass").write_text(
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,"
        "0,0,1,2,2,2,10,10,10,1\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + cues
    )
    return str(video)


def test_the_audit_reports_the_misnumbered_sidecar_with_both_scores(tmp_path):
    videos = [_write(tmp_path, n, LINES[n if n != 2 else 3]) for n in (1, 2, 3)]
    witness = SynopsisWitness(_Overviews(OVERVIEWS))

    judged = _evidence_for(videos[1], None, witness=witness)

    assert len(judged.verdicts) == 1
    verdict = judged.verdicts[0]
    assert verdict.evidence == ("synopsis_names_other_episode",)
    assert verdict.detail["episode"] == 3 and verdict.detail["other"] > verdict.detail["own"]
    assert not _evidence_for(videos[0], None, witness=witness).verdicts


def test_without_overviews_nothing_is_reported(tmp_path):
    video = _write(tmp_path, 2, LINES[3])
    _write(tmp_path, 1, LINES[1])
    assert not _evidence_for(video, None, witness=SynopsisWitness(_Overviews({}))).verdicts


def test_without_the_witness_the_audit_is_unchanged(tmp_path):
    video = _write(tmp_path, 2, LINES[3])
    assert not _evidence_for(video, None).verdicts


def test_requeue_trashes_the_sidecar_the_synopsis_names(tmp_path):
    from unittest.mock import patch

    videos = [_write(tmp_path, n, LINES[n if n != 2 else 3]) for n in (1, 2, 3)]
    sidecar = str(tmp_path / "Show - S01E02.en.ass")
    with (
        patch("services.language_agreement_audit.SynopsisWitness") as witness,
        patch("services.language_agreement_audit._library_videos_among", return_value=videos),
        patch("services.sidecar_trash.trash_batch", return_value=[sidecar]) as trash,
        patch("services.suspect_sidecars.requeue_videos") as requeue,
    ):
        witness.return_value = SynopsisWitness(_Overviews(OVERVIEWS))
        assert requeue_findings([(videos[1], "en")]) == 1
    assert trash.call_args.args[0] == [sidecar]
    requeue.assert_called_once_with([(videos[1], "en")])


def test_a_failing_overview_source_costs_the_other_evidence_nothing(tmp_path):
    class Broken:
        def season_overviews(self, video, season):
            raise AttributeError("no get_series")

    video = _write(tmp_path, 2, LINES[3])
    judged = _evidence_for(video, None, witness=SynopsisWitness(Broken()))
    assert judged.verdicts == [] and judged.sidecars


def test_the_audit_reports_a_season_one_file_saved_beside_season_two(tmp_path):
    class Seasons:
        def season_overviews(self, video, season):
            if season == 1:
                return {3: OVERVIEWS[3]}
            return {
                1: OVERVIEWS[1],
                2: OVERVIEWS[2],
                3: "A flooded tunnel traps the engineer beneath the old bridge while "
                "rescuers dig through rubble and the mayor argues about the budget.",
            }

    videos = [_write(tmp_path, 1, LINES[1], 2), _write(tmp_path, 2, LINES[2], 2)]
    wrong = _write(tmp_path, 3, LINES[3], 2)  # season 1 episode 3 saved for S02E03

    judged = _evidence_for(wrong, None, witness=SynopsisWitness(Seasons()))

    assert len(judged.verdicts) == 1
    assert judged.verdicts[0].detail["season"] == 1 and judged.verdicts[0].detail["episode"] == 3
    assert all(
        not _evidence_for(v, None, witness=SynopsisWitness(Seasons())).verdicts for v in videos
    )


def test_only_english_sidecars_are_read_against_the_english_overviews(tmp_path):
    videos = [_write(tmp_path, n, LINES[n if n != 2 else 3]) for n in (1, 2, 3)]
    for path in tmp_path.glob("*.en.ass"):
        path.rename(str(path).replace(".en.ass", ".de.ass"))
    witness = SynopsisWitness(_Overviews(OVERVIEWS))
    assert not _evidence_for(videos[1], None, witness=witness).verdicts


def test_a_file_is_not_the_episode_another_file_reads_far_more_like():
    lines = list(LINES[3])
    weak = {"two": (2, lines[: len(lines) // 2]), "three": (3, lines * 2), "one": (1, LINES[1])}
    assert "two" in judge_season({k: v for k, v in weak.items() if k != "three"}, OVERVIEWS)
    assert judge_season(weak, OVERVIEWS) == {}
