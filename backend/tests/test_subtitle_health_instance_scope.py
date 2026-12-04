"""Health findings are keyed by instance: two Sonarr instances can share an episode id (#69)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services.subtitle_health import store
from services.subtitle_health.models import (
    Issue,
    IssueType,
    ScanResult,
    Severity,
    TargetKind,
)

_TWO = [
    {"name": "Sonarr 1", "url": "http://s1:8989", "api_key": "k"},
    {"name": "Sonarr 4K", "url": "http://s2:8989", "api_key": "k"},
]


@pytest.fixture
def two_instances(app_ctx):
    import sonarr_client

    sonarr_client.invalidate_client()
    with patch("config.get_sonarr_instances", return_value=_TWO):
        yield app_ctx
    sonarr_client.invalidate_client()


def _result(path: str, episode_id: int = 5) -> ScanResult:
    issue = Issue(
        type=IssueType.ASS_ESCAPE_LEAK,
        severity=Severity.CONFIRMED,
        episode_id=episode_id,
        target_kind=TargetKind.SIDECAR,
        target_path=path,
        stream_index=None,
        lang="de",
        count=3,
        snippets=["a"],
        raw_hash="hh",
        fixable=True,
        suggested_fix="repair_escapes",
    )
    return ScanResult(episode_id=episode_id, video_path="/m/x.mkv", issues=[issue])


def test_same_episode_id_of_two_instances_keeps_both_findings(two_instances):
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance=None)
    store.persist_scan_result(_result("/b/x.de.srt"), scanner_version=1, instance="Sonarr 4K")
    first = store.get_findings_for_episode(5)
    second = store.get_findings_for_episode(5, instance="Sonarr 4K")
    assert [f["target_path"] for f in first] == ["/a/x.de.srt"]
    assert [f["target_path"] for f in second] == ["/b/x.de.srt"]


def test_rescan_of_one_instance_leaves_the_other_untouched(two_instances):
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance=None)
    store.persist_scan_result(_result("/b/x.de.srt"), scanner_version=1, instance="Sonarr 4K")
    store.persist_scan_result(
        ScanResult(5, "/m/x.mkv", []), scanner_version=1, instance="Sonarr 4K"
    )
    assert len(store.get_findings_for_episode(5)) == 1
    assert store.get_findings_for_episode(5, instance="Sonarr 4K") == []


def test_dismissing_in_one_instance_does_not_hide_the_other(two_instances):
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance=None)
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance="Sonarr 4K")
    fid = store.get_findings_for_episode(5, instance="Sonarr 4K")[0]["id"]
    store.dismiss_finding(fid)
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance=None)
    assert len(store.get_findings_for_episode(5)) == 1


def test_get_finding_refuses_another_instances_row(two_instances):
    store.persist_scan_result(_result("/b/x.de.srt"), scanner_version=1, instance="Sonarr 4K")
    fid = store.get_findings_for_episode(5, instance="Sonarr 4K")[0]["id"]
    assert store.get_finding(fid, instance="Sonarr 4K")["id"] == fid
    assert store.get_finding(fid, instance=None) is None


def test_single_instance_rows_use_the_empty_name(app_ctx):
    from db.models.core import SubtitleHealthFinding

    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1)
    assert [r.instance_name for r in SubtitleHealthFinding.query.all()] == [""]


def test_report_counts_equal_episode_ids_of_two_instances_twice(two_instances):
    store.persist_scan_result(_result("/a/x.de.srt"), scanner_version=1, instance=None)
    store.persist_scan_result(_result("/b/x.de.srt"), scanner_version=1, instance="Sonarr 4K")
    assert store.report_summary()["affected_episodes"] == 2


def test_scan_episode_passes_its_instance_to_the_store(app_ctx):
    from services.subtitle_health import scan as scan_mod

    with (
        patch.object(scan_mod, "_list_embedded_targets", return_value=[]),
        patch("services.subtitle_health.store.persist_scan_result") as persist,
    ):
        scan_mod.scan_episode(5, "/m/x.mkv", [], instance="Sonarr 4K")
    assert persist.call_args.kwargs["instance"] == "Sonarr 4K"
