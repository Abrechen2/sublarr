"""Probe gate for wanted items (Forgejo #3): verified / analyzing / unanalyzable.

The state lives on the row (``wanted_items.probe_state`` + ``probe_reason``);
NULL means "not classified". The scan sets it where it already probes.
"""

from unittest.mock import MagicMock, patch

import pytest

from services.wanted_item_scanner import (
    PROBE_REFUSED,
    classify_probe,
)


@pytest.fixture(autouse=True)
def _no_pending_kind_rows():
    with patch("db.wanted.get_wanted_ids_of_kind", return_value=[]):
        yield


# --- classification ---------------------------------------------------------


def test_probe_data_means_verified():
    assert classify_probe("/m/a.mkv", {"streams": []}, probing=True) == ("verified", "")


def test_failed_probe_is_unanalyzable():
    assert classify_probe("/m/a.mkv", None, probing=True) == ("unanalyzable", "probe_failed")


def test_unsupported_container_is_unanalyzable():
    state = classify_probe("/m/season.iso", None, probing=True)
    assert state == ("unanalyzable", "unsupported_container")


def test_refused_probe_is_analyzing():
    assert classify_probe("/m/a.mkv", PROBE_REFUSED, probing=True) == ("analyzing", "")


def test_no_probe_configured_leaves_row_unclassified():
    assert classify_probe("/m/a.mkv", None, probing=False) == (None, "")


# --- scanner writes the state -----------------------------------------------


def _scan_movie(tmp_path, probe_result=None, probe_exc=None, name="movie.mkv"):
    from services.wanted_item_scanner import scan_radarr_movie

    video = tmp_path / name
    video.write_bytes(b"\x00" * 100)
    mapped = str(video)
    settings = MagicMock(
        target_language="de",
        target_language_name="German",
        use_embedded_subs=True,
        upgrade_enabled=False,
    )
    movie = {"hasFile": True, "id": 1, "title": "M", "movieFile": {"path": mapped}}
    upsert = MagicMock(return_value=(1, False))
    with (
        patch("services.wanted_item_scanner.map_path", return_value=mapped),
        patch(
            "services.wanted_item_scanner.get_movie_profile",
            return_value={
                "target_languages": ["de"],
                "target_language_names": ["German"],
                "forced_preference": "disabled",
            },
        ),
        patch("services.wanted_item_scanner.detect_existing_target_for_lang", return_value=None),
        patch(
            "services.wanted_item_scanner.get_media_streams",
            return_value=probe_result,
            side_effect=probe_exc,
        ),
        patch("services.wanted_item_scanner.upsert_wanted_item", upsert),
    ):
        scan_radarr_movie(MagicMock(), movie, settings)
    return upsert


def test_scan_marks_probed_gap_verified(tmp_path):
    upsert = _scan_movie(tmp_path, probe_result={"streams": []})
    assert upsert.call_args.kwargs["probe_state"] == "verified"


def test_scan_marks_ffprobe_error_unanalyzable(tmp_path):
    upsert = _scan_movie(tmp_path, probe_exc=RuntimeError("boom"))
    assert upsert.call_args.kwargs["probe_state"] == "unanalyzable"
    assert upsert.call_args.kwargs["probe_reason"] == "probe_failed"


def test_scan_marks_unsupported_container(tmp_path):
    upsert = _scan_movie(tmp_path, name="season.iso")
    assert upsert.call_args.kwargs["probe_state"] == "unanalyzable"
    assert upsert.call_args.kwargs["probe_reason"] == "unsupported_container"


# --- repository: persistence, filter, summary -------------------------------


def _seed(client):
    from db.wanted import upsert_wanted_item

    rows = {}
    for name, state, reason in [
        ("v", "verified", ""),
        ("a", "analyzing", ""),
        ("u", "unanalyzable", "probe_failed"),
        ("n", None, ""),
    ]:
        rows[name], _ = upsert_wanted_item(
            "episode",
            f"/media/{name}.mkv",
            title=name,
            target_language="de",
            probe_state=state,
            probe_reason=reason,
        )
    return rows


def test_upsert_persists_and_row_exposes_state(client):
    with client.application.app_context():
        from db.wanted import get_wanted_items

        _seed(client)
        data = {r["title"]: r for r in get_wanted_items()["data"]}
    assert data["u"]["probe_state"] == "unanalyzable"
    assert data["u"]["probe_reason"] == "probe_failed"
    assert data["n"]["probe_state"] is None


def test_upsert_without_state_keeps_existing_classification(client):
    with client.application.app_context():
        from db.wanted import get_wanted_items, upsert_wanted_item

        _seed(client)
        upsert_wanted_item("episode", "/media/v.mkv", title="v", target_language="de")
        data = {r["title"]: r for r in get_wanted_items()["data"]}
    assert data["v"]["probe_state"] == "verified"


def test_filter_by_probe_state(client):
    with client.application.app_context():
        from db.wanted import get_wanted_items

        _seed(client)
        titles = lambda **kw: {r["title"] for r in get_wanted_items(**kw)["data"]}  # noqa: E731
        assert titles(probe_state="verified") == {"v"}
        assert titles(probe_state="unanalyzable") == {"u"}
        assert titles(probe_state="unclassified") == {"n"}


def test_summary_counts_per_state(client):
    with client.application.app_context():
        from db.wanted import get_wanted_summary

        _seed(client)
        summary = get_wanted_summary()
    assert summary["by_probe_state"] == {
        "verified": 1,
        "analyzing": 1,
        "unanalyzable": 1,
        "unclassified": 1,
    }


def test_list_endpoint_filters_by_probe_state(client):
    with client.application.app_context():
        _seed(client)
    resp = client.get("/api/v1/wanted?probe_state=unanalyzable")
    assert resp.status_code == 200
    assert [r["title"] for r in resp.get_json()["data"]] == ["u"]
    assert client.get("/api/v1/wanted?probe_state=bogus").status_code == 400
    assert "by_probe_state" in client.get("/api/v1/wanted/summary").get_json()
