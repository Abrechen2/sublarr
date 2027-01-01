"""The audits must not report, or act on, what they cannot know (Sublarr #171)."""

import json
import os
import time
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import event

from db.models.providers import SubtitleDownload
from db.providers import record_subtitle_download
from extensions import db
from services import duplicate_dialogue_audit as dup
from services import suspect_sidecars
from services import wrong_episode_audit as wrong
from services.sonarr_library import SonarrLibrary, SonarrUnavailableError, season_sizes
from tests import test_duplicate_dialogue_audit as dup_lib
from tests.test_wrong_episode_audit import ASS, _download

DAY = 86400


def _season_rows(*sizes, absolute=True):
    count, rows = 0, []
    for season, size in enumerate(sizes, 1):
        for episode in range(1, size + 1):
            count += 1
            row = {"seasonNumber": season, "episodeNumber": episode}
            rows.append({**row, "absoluteEpisodeNumber": count} if absolute else row)
    return rows


ROWS = _season_rows(25, 12, 22)  # S03E01 is the 38th episode, S02E02 the 27th


def _sonarr(path, rows=ROWS):
    """A Sonarr holding ``path``; None for the path or the rows means: no answer."""
    client = MagicMock()
    client.list_series.return_value = path and [{"id": 1, "path": str(path), "title": "Show"}]
    client.get_series.return_value = client.list_series.return_value or []
    client.list_episodes.return_value = rows
    return client


@pytest.fixture
def library(app_ctx, tmp_path):
    suspect_sidecars.invalidate_cache()
    with (
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("config.map_path", side_effect=lambda p: p),
    ):
        yield tmp_path
    suspect_sidecars.invalidate_cache()


def _scan(client=None, **instances):
    names = [{"name": n} for n in instances]
    with (
        patch("config.get_sonarr_instances", return_value=names),
        patch(
            "sonarr_client.get_sonarr_client",
            side_effect=lambda name=None: instances[name] if name else client,
        ),
    ):
        return wrong.scan_wrong_episodes()


def _flags(findings):
    return [(f.unverified, f.unverified_reason) for f in findings]


class TestSonarrLookup:
    def test_a_video_of_the_second_instance_gets_its_numbering(self, library):
        _download(library, "Show - S03E01", "[SubsPlease] Show - 38 (1080p)")
        assert _scan(tv=_sonarr("/tv", []), anime=_sonarr(library)) == []

    @pytest.mark.parametrize("series, episodes", [(None, ROWS), ("here", None)])
    def test_an_outage_never_makes_a_certain_finding(self, library, series, episodes):
        video = _download(library, "Show - S03E01", "[SubsPlease] Show - 38 (1080p)")
        findings = _scan(_sonarr(series and library, episodes))
        assert _flags(findings) == [(True, "numbering")]
        assert wrong.requeue_findings(findings) == 0
        assert os.path.exists(video.replace(".mkv", ".de.ass"))

    def test_one_silent_instance_leaves_a_video_of_another_decided(self, library):
        _download(library, "Show - S02E05", "Show - S01E05")
        findings = _scan(down=_sonarr(None), up=_sonarr(library))
        assert _flags(findings) == [(False, "")]

    def test_the_deepest_series_folder_owns_the_video(self, library):
        outer, inner = _sonarr(library), _sonarr(library / "Show")
        with (
            patch("config.get_sonarr_instances", return_value=[{"name": "a"}, {"name": "b"}]),
            patch(
                "sonarr_client.get_sonarr_client", side_effect=lambda n: {"a": outer, "b": inner}[n]
            ),
        ):
            assert SonarrLibrary().series_of(str(library / "Show" / "x.mkv"))[0] == 1

    def test_no_answer_is_an_error_and_no_series_is_not(self, library):
        for path, expected in ((None, SonarrUnavailableError), ("/other", None)):
            with (
                patch("config.get_sonarr_instances", return_value=[]),
                patch("sonarr_client.get_sonarr_client", return_value=_sonarr(path)),
            ):
                if expected:
                    with pytest.raises(expected):
                        SonarrLibrary().series_of(str(library / "x.mkv"))
                else:
                    assert SonarrLibrary().series_of(str(library / "x.mkv")) is None

    def test_a_season_with_a_gap_has_no_known_size(self):
        rows = [r for r in _season_rows(3, 3) if r["absoluteEpisodeNumber"] != 2]
        assert season_sizes(rows) == {2: 3}

    def test_a_requeue_rescans_the_series_in_its_own_instance(self, library):
        video = _download(library, "Show - S02E05", "Show - S01E05")
        clients = {"tv": _sonarr("/tv"), "anime": _sonarr(library)}
        scanner = MagicMock()
        scanner.scan_series.return_value = {"added": 1}
        with (
            patch("config.get_sonarr_instances", return_value=[{"name": n} for n in clients]),
            patch("sonarr_client.get_sonarr_client", side_effect=clients.get),
            patch("services.wanted_scanner.get_scanner", return_value=scanner),
        ):
            suspect_sidecars.requeue_videos([(video, "de")])
        scanner.scan_series.assert_called_once_with(1, "anime")

    def test_a_language_no_profile_wants_is_logged_as_not_searched(self, library, caplog):
        video = _download(library, "Show - S02E05", "Show - S01E05")
        scanner = MagicMock()
        scanner.scan_series.return_value = {"added": 0}
        with (
            caplog.at_level("INFO", logger="services.suspect_sidecars"),
            patch("config.get_sonarr_instances", return_value=[]),
            patch("sonarr_client.get_sonarr_client", return_value=_sonarr(library)),
            patch("services.wanted_scanner.get_scanner", return_value=scanner),
        ):
            suspect_sidecars.requeue_videos([(video, "en")])
        assert "no profile wants en" in caplog.text


class TestNumbering:
    def test_any_episode_of_a_double_episode_may_be_the_named_one(self, library):
        _download(library, "Show - S02E01-E02", "[Group] Show - 27 (1080p)")
        assert _scan(_sonarr(library)) == []

    def test_season_sizes_stand_in_for_a_missing_absolute_number(self, library):
        _download(library, "Show - S03E01", "Show S03E38 1080p WEB-DL")
        assert _scan(_sonarr(library, _season_rows(25, 12, 22, absolute=False))) == []

    def test_a_number_the_season_can_hold_is_left_to_the_user(self, library):
        _download(library, "Show - S02E05", "Show S02E11 1080p WEB-DL")
        findings = _scan(_sonarr(library, _season_rows(6, 24, absolute=False)))
        assert _flags(findings) == [(True, "numbering")]

    @pytest.mark.parametrize(
        "release, flags",
        [
            ("Show S03E40 1080p WEB-DL", (True, "numbering")),  # may count on from season 1
            ("[Group] Show - 40 (1080p)", (True, "numbering")),
            ("Show S03E03 1080p WEB-DL", (False, "")),  # next door: no seasons fit between
            ("Show S03E01 1080p WEB-DL", (False, "")),
            ("Show S02E40 1080p WEB-DL", (False, "")),
        ],
    )
    def test_without_sonarr_a_high_number_is_only_a_hint(self, library, release, flags):
        _download(library, "Show - S03E02", release)
        assert _flags(_scan()) == [flags]

    @pytest.mark.parametrize(
        "video, release, cleared",
        [
            (
                "Show - S03E02 - Wild Cats [1080p]",
                "Show S03E40 Wild Cats 1080p WEB-DL",
                True,
            ),
            ("Show - S03E02 - Wild Cats", "Show - S03E40 - Wild Cats.ass", True),
            ("Show - S03E02 - Wild Cats [1080p]", "Show S03E40 Tame Dogs 1080p", False),
            ("Show - S03E02 - Hope Bluray-1080p", "Show S03E40 Hope", True),
            ("Show - S03E02 - Kota Bluray-1080p", "Show S03E40 Kota_[eng]", True),
            ("Show - S03E02 - Hope Bluray-1080p", "Show S03E05 Hope 1080p", False),
            ("Show.S03E02-GROUP", "Show.S03E40-GROUP", False),
            ("Show.S03E02.PROPER.1080p", "Show.S03E40.PROPER.1080p", False),
            ("Show - S03E02 - Episode 2 [1080p]", "Show S03E40 Episode 2 1080p", False),
        ],
    )
    def test_the_same_episode_title_clears_another_number(self, library, video, release, cleared):
        _download(library, video, release)
        assert (_scan() == []) is cleared


class TestWhichFile:
    def _forced(self, video, release):
        record_subtitle_download("subdl", "f1", "de", "ass", video, 50, source="provider")
        row = db.session.query(SubtitleDownload).filter_by(provider_name="subdl").one()
        row.subtitle_type = "forced"
        row.decision_log_json = json.dumps({"final": {"filename": release}})
        db.session.commit()

    def test_a_forced_download_does_not_hide_the_wrong_full_track(self, library):
        self._forced(_download(library, "Show - S02E05", "Show - S01E05"), "Show S02E05 forced")
        assert len(_scan()) == 1

    def test_a_forced_download_does_not_condemn_the_full_track(self, library):
        self._forced(_download(library, "Show - S02E05", "Show - S02E05"), "Show S01E05 forced")
        assert _scan() == []

    @pytest.mark.parametrize(
        "ext, age, flags",
        [
            ("ass", 90 * DAY, []),  # the download wrote another file
            ("srt", 90 * DAY, []),
            ("srt", DAY / 2, [(True, "file")]),  # a share's clock may be off by hours
            ("srt", 60, [(False, "")]),
        ],
    )
    def test_a_file_older_than_the_download_is_not_the_download(self, library, ext, age, flags):
        video = _download(library, "Show - S02E05", "Show - S01E05", fmt="srt")
        os.remove(video.replace(".mkv", ".de.srt"))
        path = video.replace(".mkv", f".de.{ext}")
        with open(path, "w") as fh:
            fh.write(ASS)
        os.utime(path, (time.time() - age,) * 2)
        assert _flags(_scan()) == flags

    def test_a_clean_library_costs_no_work_per_file(self, library):
        def cost():
            queries = []
            listener = lambda *args: queries.append(args[2])  # noqa: E731
            event.listen(db.engine, "before_cursor_execute", listener)
            try:
                with patch.object(suspect_sidecars, "_file_digest") as digest:
                    assert _scan() == []
                digest.assert_not_called()
            finally:
                event.remove(db.engine, "before_cursor_execute", listener)
            return len(queries)

        _download(library, "Show - S01E01", "Show S01E01 1080p")
        one = cost()
        for n in range(2, 12):
            _download(library, f"Show - S01E{n:02d}", f"Show S01E{n:02d} 1080p")
        assert cost() == one


class TestDuplicateDialogue:
    def _groups(self, rows=()):
        with patch(
            "services.duplicate_dialogue_numbering.SeriesNumbering._episodes", lambda _s: list(rows)
        ):
            (group,) = dup.scan_duplicate_dialogue().groups
        return group, {m.episode: m for m in group.members}

    def _two(self, library, first, second, release, of):
        videos = {
            n: dup_lib._episode(library, n, {"de.ass": dup_lib._ass(1)}) for n in (first, second)
        }
        dup_lib._download(videos[of], "de", release)

    def test_a_number_counted_on_in_its_own_season_is_no_mismatch(self, library):
        self._two(library, "Show - S03E01", "Show - S03E02", "Show S03E38 1080p", "Show - S03E01")
        group, members = self._groups(ROWS)
        assert members["S03E01"].provenance == "unknown" and group.undecided

    def test_the_neighbouring_episode_stays_a_mismatch_without_sonarr(self, library):
        self._two(library, "Show - S02E05", "Show - S02E06", "Show S02E06 1080p", "Show - S02E05")
        group, members = self._groups()
        assert members["S02E05"].flagged and not group.undecided

    def test_a_bare_number_beside_another_season_is_no_match(self, library):
        self._two(
            library, "Show - S01E05", "Show - S02E05", "Show S2 - 05 (1080p)", "Show - S01E05"
        )
        group, members = self._groups(ROWS)
        assert members["S01E05"].provenance == "unknown" and group.undecided

    def test_a_bare_number_of_another_absolute_episode_is_no_match(self, library):
        self._two(library, "Show - S01E05", "Show - S02E05", "Show - 05 (1080p)", "Show - S02E05")
        assert self._groups(ROWS)[1]["S02E05"].provenance == "unknown"

    def test_a_second_file_of_the_same_episode_condemns_nobody(self, library):
        dup_lib._episode(library, "Show - S01E05 - 1080p", {"de.ass": dup_lib._ass(1)})
        dup_lib._episode(library, "Show - S01E05 - 720p", {"de.srt": dup_lib._srt(1)})
        dup_lib._episode(library, "Show - S01E06", {"de.ass": dup_lib._ass(1)})
        group, _members = self._groups()
        assert group.undecided

    def test_a_copy_in_another_format_does_not_outweigh_the_own_release(self, library):
        self._two(library, "Show - S01E05", "Show - S01E06", "Show S01E05 1080p", "Show - S01E05")
        dup_lib._episode(library, "Show - S02E05", {"de.srt": dup_lib._srt(1)})
        _group, members = self._groups(ROWS)
        assert not members["S01E05"].flagged

    def test_a_special_can_still_own_the_text(self, library):
        for n in ("Show - S01E05", "Show - S01E06"):
            dup_lib._episode(library, n, {"de.ass": dup_lib._ass(1)})
        dup_lib._episode(library, "Show - S00E01", {"de.srt": dup_lib._srt(1)})
        group, members = self._groups()
        assert not group.undecided and all(m.flagged for m in members.values())
