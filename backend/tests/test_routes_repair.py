"""The repair API. Scanning must be free; running must be exclusive."""

from unittest.mock import patch

from services.repair.scanner import RepairCandidate, ScanReport


def _report(candidates=()):
    return ScanReport(
        candidates=list(candidates),
        untouched=5,
        missing_from_disk=2,
        unresolvable=1,
        already_repaired=0,
    )


def test_scan_reports_damage_and_where_the_originals_come_from(client, tmp_path):
    sidecar = tmp_path / "Show - S01E01.de.srt"
    sidecar.write_text("damaged", encoding="utf-8")
    candidate = RepairCandidate(
        file_path=str(sidecar),
        language="de",
        fmt="srt",
        original_hash="deadbeef",
        provider="opensubtitles",
        subtitle_id="1",
    )

    with patch("services.repair.scanner.scan", return_value=_report([candidate])):
        resp = client.get("/api/v1/repair/scan?language=de")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["damaged"] == 1
    assert body["needs_download"] == 1
    assert body["needs_download_by_provider"] == {"opensubtitles": 1}
    assert body["recoverable_from_backup"] == 0


def test_scan_does_not_download_anything(client, tmp_path):
    """A scan must never cost provider quota — it is a local hash comparison."""
    sidecar = tmp_path / "Show - S01E02.de.srt"
    sidecar.write_text("damaged", encoding="utf-8")
    candidate = RepairCandidate(
        file_path=str(sidecar),
        language="de",
        fmt="srt",
        original_hash="deadbeef",
        provider="opensubtitles",
        subtitle_id="1",
    )

    with (
        patch("services.repair.scanner.scan", return_value=_report([candidate])),
        patch("services.repair.runner.fetch_original") as download,
    ):
        resp = client.get("/api/v1/repair/scan")

    assert resp.status_code == 200
    download.assert_not_called()


def test_run_starts_a_pass(client):
    with patch("services.repair.job.start", return_value=True) as start:
        resp = client.post("/api/v1/repair/run", json={"language": "de", "dry_run": True})

    assert resp.status_code == 202
    assert resp.get_json()["dry_run"] is True
    assert start.call_args.kwargs["language"] == "de"


def test_run_passes_local_only(client):
    with patch("services.repair.job.start", return_value=True) as start:
        resp = client.post("/api/v1/repair/run", json={"local_only": True})

    assert resp.status_code == 202
    assert resp.get_json()["local_only"] is True
    assert start.call_args.kwargs["local_only"] is True


def test_a_second_pass_is_refused(client):
    """Two passes would race on the same files and spend the quota twice."""
    with patch("services.repair.job.start", return_value=False):
        resp = client.post("/api/v1/repair/run", json={})

    assert resp.status_code == 409


def test_status_reports_progress(client):
    with patch(
        "services.repair.job.get_state",
        return_value={"running": True, "total": 2413, "done": 17, "repaired": 15},
    ):
        resp = client.get("/api/v1/repair/status")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["total"] == 2413
    assert body["done"] == 17


def test_wrong_episodes_lists_findings(client):
    from services.wrong_episode_audit import WrongEpisodeFinding

    finding = WrongEpisodeFinding(
        video="/tv/Clevatess - S02E12.mkv",
        sidecar="/tv/Clevatess - S02E12.de.srt",
        language="de",
        provider="opensubtitles",
        subtitle_id="11975292",
        release="Clevatess - S01E12 [CR WEB-DL 1080p]",
        reason="names S01E12, query is S02E12",
    )
    with patch("services.wrong_episode_audit.scan_wrong_episodes", return_value=[finding]):
        rv = client.get("/api/v1/repair/wrong-episodes")
    assert rv.status_code == 200
    body = rv.get_json()
    assert body["count"] == 1
    assert body["findings"][0]["release"] == "Clevatess - S01E12 [CR WEB-DL 1080p]"


def test_wrong_episodes_requeue_runs_in_the_background(client):
    import threading
    from types import SimpleNamespace

    done = threading.Event()
    normal = SimpleNamespace(sidecar="/a.de.ass", format_changed=False)
    converted = SimpleNamespace(sidecar="/b.de.ass", format_changed=True)
    with (
        patch("services.wrong_episode_audit.scan_wrong_episodes", return_value=[normal, converted]),
        patch(
            "services.wrong_episode_audit.requeue_findings",
            side_effect=lambda findings, **kw: done.set() or len(findings),
        ) as requeue,
    ):
        rv = client.post("/api/v1/repair/wrong-episodes/requeue", json={})
        assert rv.status_code == 202
        assert done.wait(5)
        requeue.assert_called_once_with([normal], allow_unverified=False)  # bulk: no unverified


def test_wrong_episodes_requeue_takes_only_the_picked_sidecars(client):
    import threading
    from types import SimpleNamespace

    done = threading.Event()
    taken = []
    found = [SimpleNamespace(sidecar="/a.de.srt"), SimpleNamespace(sidecar="/b.de.srt")]

    def _requeue(findings, **kw):
        taken.append(kw)
        taken.extend(f.sidecar for f in findings)
        done.set()
        return len(findings)

    with (
        patch("services.wrong_episode_audit.scan_wrong_episodes", return_value=found),
        patch("services.wrong_episode_audit.requeue_findings", side_effect=_requeue),
    ):
        rv = client.post("/api/v1/repair/wrong-episodes/requeue", json={"sidecars": ["/b.de.srt"]})
        assert rv.status_code == 202
        assert done.wait(5)
    assert taken == [{"allow_unverified": False}, "/b.de.srt"]  # no digest, no unverified file


def test_wrong_episodes_requeue_rejects_a_malformed_selection(client):
    rv = client.post("/api/v1/repair/wrong-episodes/requeue", json={"sidecars": "x"})
    assert rv.status_code == 400


def test_scan_counts_an_encoding_candidate_as_a_download(client):
    # Its .bak was written by the old decode and holds the damage too, so the
    # pass never restores it from there; the scan must not promise that.
    from types import SimpleNamespace

    encoding = SimpleNamespace(file_path="/x/a.de.srt", provider="subdl", kind="encoding")
    pipeline = SimpleNamespace(file_path="/x/b.de.srt", provider="opensubtitles", kind="pipeline")
    report = SimpleNamespace(
        candidates=[encoding, pipeline],
        repairable=2,
        untouched=0,
        missing_from_disk=0,
        unresolvable=0,
        quarantined=0,
        unprovable_after_download=0,
        already_repaired=0,
        partially_repaired=[],
    )
    with (
        patch("services.repair.scanner.scan", return_value=report),
        patch(
            "services.repair.runner._pristine_bak",
            side_effect=lambda c: b"original",  # both have a hash-matching .bak
        ),
    ):
        body = client.get("/api/v1/repair/scan").get_json()

    assert body["recoverable_from_backup"] == 1
    assert body["needs_download_by_provider"] == {"subdl": 1}


def test_wrong_episode_requeue_only_accepts_the_bytes_the_user_selected(client):
    import threading
    from types import SimpleNamespace

    done = threading.Event()
    a = SimpleNamespace(sidecar="/a.de.srt", sidecar_sha="a" * 64)
    b = SimpleNamespace(sidecar="/b.de.srt", sidecar_sha="b" * 64)
    with (
        patch("services.wrong_episode_audit.scan_wrong_episodes", return_value=[a, b]),
        patch(
            "services.wrong_episode_audit.requeue_findings",
            side_effect=lambda rows, **kw: done.set(),
        ) as run,
    ):
        rv = client.post(
            "/api/v1/repair/wrong-episodes/requeue",
            json={
                "sidecars": [a.sidecar, b.sidecar],
                "sidecar_sha": {a.sidecar: "c" * 64, b.sidecar: b.sidecar_sha},
            },
        )
        assert rv.status_code == 202
        assert done.wait(5)
        run.assert_called_once_with([b], allow_unverified=True)
