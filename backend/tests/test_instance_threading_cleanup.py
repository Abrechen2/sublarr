"""Foreign-track cleanup protections follow the title's own instance (Forgejo #69)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from db.models.core import SeriesSettings
from extensions import db

_TWO = [{"name": "Sonarr 1"}, {"name": "Sonarr 4K"}]


def _now():
    return datetime.now(UTC)


@pytest.fixture
def two_instances(app_ctx):
    from services import instance_scope

    instance_scope.forget_owner_cache()
    with (
        patch("config.get_sonarr_instances", return_value=_TWO),
        patch("config.get_radarr_instances", return_value=[{"name": "R1"}, {"name": "R2"}]),
    ):
        yield app_ctx
    instance_scope.forget_owner_cache()


def _settings(instance_name, series_id, **fields):
    db.session.add(
        SeriesSettings(
            instance_name=instance_name, sonarr_series_id=series_id, updated_at=_now(), **fields
        )
    )
    db.session.commit()


def test_per_item_switch_reads_the_items_own_instance(two_instances):
    from services.foreign_track_cleanup import foreign_track_cleanup_decision

    _settings("", 12, cleanup_foreign_tracks=True)
    _settings("Sonarr 4K", 12, cleanup_foreign_tracks=False)
    with patch("config.get_settings", return_value=MagicMock(cleanup_foreign_tracks_default=True)):
        a = {"sonarr_series_id": 12, "instance_name": "Sonarr 1"}
        b = {"sonarr_series_id": 12, "instance_name": "Sonarr 4K"}
        assert foreign_track_cleanup_decision(a) is True
        assert foreign_track_cleanup_decision(b) is False


def test_resolve_policy_reads_the_instances_own_override(two_instances):
    from services.foreign_tracks.policy import resolve_policy

    _settings("", 12, cleanup_keep_sdh=False)
    _settings("Sonarr 4K", 12, cleanup_keep_sdh=True)
    assert resolve_policy(series_id=12).keep_sdh is False
    assert resolve_policy(series_id=12, instance_name="Sonarr 4K").keep_sdh is True


def test_sweep_excludes_the_second_instances_series(two_instances):
    """B/12 is switched off with the global switch on: B's folder must be protected,
    asked from B's own client, not the default one."""
    from services.foreign_tracks.policy import override_paths

    _settings("Sonarr 4K", 12, cleanup_foreign_tracks=False)
    clients = {}

    def client_for(name=None):
        c = MagicMock()
        c.health_check.return_value = (True, "")
        c.lookup_series.return_value = (200, {"path": f"/tv/{name or 'default'}/Show"})
        clients[name] = c
        return c

    with (
        patch("sonarr_client.get_sonarr_client", side_effect=client_for),
        patch("radarr_client.get_radarr_client", return_value=None),
        patch("config_utils.map_path", side_effect=lambda p: p),
    ):
        result = override_paths()
    assert result.complete is True
    assert result.excluded == ["/tv/Sonarr 4K/Show"]
    assert None not in clients  # the default client never answered for B's row


# --- search path: format requirement and fansub preferences -----------------


def test_format_requirement_reads_the_items_own_instance(two_instances):
    from services.series_format import get_series_format_requirement

    _settings("", 12, subtitle_format_requirement=None)
    _settings("Sonarr 4K", 12, subtitle_format_requirement="require_ass")
    assert get_series_format_requirement(12) is None
    assert get_series_format_requirement(12, "Sonarr 1") is None
    assert get_series_format_requirement(12, "Sonarr 4K") == "require_ass"


def _run_search(item):
    """search_wanted_item with every provider call stubbed; returns (manager, prefs spy)."""
    from wanted_search import search as ws

    manager = MagicMock()
    manager.search.return_value = []
    spy = MagicMock(return_value=None)
    with (
        patch.object(ws, "get_wanted_item", return_value=item),
        patch.object(ws, "wanted_item_path_refusal", return_value=None),
        patch.object(ws, "get_provider_manager", return_value=manager),
        patch.object(ws, "build_query_from_wanted", return_value=MagicMock()),
        patch("wanted_search.process._load_profile_filters", return_value={}),
        patch("wanted_search.process._item_source_language", return_value="en"),
        patch("db.repositories.fansub_prefs.FansubPreferenceRepository.get_fansub_prefs", spy),
    ):
        ws.search_wanted_item(item["id"])
    return manager, spy


def test_search_passes_the_instance_to_fansub_prefs_and_format(two_instances):
    _settings("Sonarr 4K", 12, subtitle_format_requirement="require_ass")
    item = {
        "id": 1,
        "sonarr_series_id": 12,
        "instance_name": "Sonarr 4K",
        "target_language": "de",
    }
    manager, spy = _run_search(item)
    spy.assert_called_once_with(12, "Sonarr 4K")
    # require_ass of B skips the two SRT searches
    assert manager.search.call_count == 2

    manager_a, _ = _run_search(dict(item, instance_name="Sonarr 1"))
    assert manager_a.search.call_count == 4


# --- processing pipeline ------------------------------------------------------


def _hi_removal_ran(path, series_id, instance_name):
    from services.processing_pipeline import _run_pipeline_for_path

    seen = []
    cfg = MagicMock(
        auto_process_hi_removal=False,
        auto_process_common_fixes=False,
        auto_process_credit_removal=False,
    )
    with (
        patch("services.processing_pipeline.get_settings", return_value=cfg),
        patch("subtitle_processor.apply_mods", side_effect=lambda p, mods: seen.append(mods)),
    ):
        _run_pipeline_for_path(path, series_id, instance_name)
    return bool(seen)


def test_pipeline_uses_the_setting_of_the_downloads_instance(two_instances, tmp_path):
    _settings("", 12, processing_config='{"hi_removal": true}')
    _settings("Sonarr 4K", 12, processing_config='{"hi_removal": false}')
    sub = str(tmp_path / "ep.de.srt")
    assert _hi_removal_ran(sub, 12, "Sonarr 1") is True
    assert _hi_removal_ran(sub, 12, "Sonarr 4K") is False


def test_sidecar_lookup_by_path_keeps_the_instance(two_instances, tmp_path):
    from db.models.core import WantedItem
    from services.processing_pipeline import process_new_sidecar, series_for_sidecar

    video = tmp_path / "Ep.mkv"
    now = _now()
    db.session.add(
        WantedItem(
            item_type="episode",
            sonarr_series_id=12,
            instance_name="Sonarr 4K",
            file_path=str(video),
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()
    sub = str(tmp_path / "Ep.de.srt")
    assert series_for_sidecar(sub) == (12, "Sonarr 4K")
    with patch("services.processing_pipeline._run_pipeline_for_path") as pipeline:
        process_new_sidecar(sub)
    pipeline.assert_called_once_with(sub, series_id=12, instance_name="Sonarr 4K")


def test_save_subtitle_hands_the_instance_to_the_pipeline(two_instances, tmp_path):
    from unittest.mock import patch as _p

    from providers.base import SubtitleFormat, SubtitleResult
    from providers.download_manager import save_subtitle

    srt = b"1\n00:00:01,000 --> 00:00:02,000\nHello there, how are you?\n\n"
    result = SubtitleResult(
        provider_name="p",
        subtitle_id="1",
        language="de",
        format=SubtitleFormat.SRT,
        content=srt,
    )
    cfg = MagicMock(media_path=str(tmp_path))
    with (
        _p("providers.download_manager.get_settings", return_value=cfg, create=True),
        _p("config.get_settings", return_value=cfg),
        _p("services.processing_pipeline._run_pipeline_for_path") as pipeline,
    ):
        save_subtitle(result, str(tmp_path / "Ep.de.srt"), series_id=12, instance_name="Sonarr 4K")
    assert pipeline.call_args.kwargs["instance_name"] == "Sonarr 4K"


# --- absolute order and audio pin ---------------------------------------------


def test_absolute_order_and_audio_pin_are_per_instance(two_instances):
    from db.repositories.anidb import AnidbRepository
    from db.repositories.series_audio import SeriesAudioRepository

    anidb, audio = AnidbRepository(), SeriesAudioRepository()
    anidb.set_absolute_order(12, True, "Sonarr 4K")
    audio.set_audio_track_pref(12, 3, "Sonarr 4K")
    assert anidb.get_absolute_order(12, "Sonarr 4K") is True
    assert anidb.get_absolute_order(12, "Sonarr 1") is False
    assert audio.get_audio_track_pref(12, "Sonarr 4K") == 3
    assert audio.get_audio_track_pref(12) is None
    assert anidb.get_series_settings(12, "Sonarr 4K")["absolute_order"] == 1
    assert anidb.get_series_settings(12) is None


def test_the_enricher_reads_the_absolute_order_of_the_items_instance(two_instances):
    from db.repositories.anidb import AnidbRepository
    from wanted_search.metadata_enrichers import _resolve_anidb_absolute_episode

    repo = AnidbRepository()
    repo.set_absolute_order(12, True, "Sonarr 4K")
    item = {"id": 1, "item_type": "episode", "sonarr_series_id": 12}
    for instance, expected in (("Sonarr 1", None), ("Sonarr 4K", 77)):
        query = MagicMock(absolute_episode=None, tvdb_id=5, season=1, episode=2)
        with patch.object(AnidbRepository, "get_anidb_absolute", return_value=77):
            _resolve_anidb_absolute_episode(query, dict(item, instance_name=instance))
        assert query.absolute_episode == expected


class TestTheSweepResolvesTheDefaultKeyToTheOwner:
    """Codex review: reordering to [B, A] must not send A's protected rows to B's client."""

    def _probe(self, names):
        from unittest.mock import patch

        from services import instance_scope
        from services.foreign_tracks.policy import _ArrProbe

        instance_scope.forget_owner_cache()
        calls = []
        instances = [{"name": n, "url": f"http://{n.lower()}"} for n in names]
        patcher = (
            patch("config.get_sonarr_instances", return_value=instances),
            patch(
                "sonarr_client.get_sonarr_client",
                side_effect=lambda n=None: calls.append(n) or object(),
            ),
        )
        return _ArrProbe("series", ""), calls, patcher

    def test_the_pinned_owner_keeps_its_client_after_a_reorder(self, app_ctx):
        from services import instance_scope

        probe, calls, (p1, p2) = self._probe(["A", "B"])
        with p1, p2:
            instance_scope.ensure_pinned()
        probe, calls, (p1, p2) = self._probe(["B", "A"])
        with p1, p2:
            assert probe._get_client() is not None
        assert calls == ["A"]

    def test_a_removed_owner_has_no_client_not_the_first_ones(self, app_ctx):
        from services import instance_scope

        probe, calls, (p1, p2) = self._probe(["A", "B"])
        with p1, p2:
            instance_scope.ensure_pinned()
        probe, calls, (p1, p2) = self._probe(["B"])
        with p1, p2:
            assert probe._get_client() is None
        assert calls == []
