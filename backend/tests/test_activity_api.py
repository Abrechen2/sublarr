"""GET /api/v1/activity filters and GET /api/v1/activity/facets."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def _seed(app):
    from db.models.activity import ActivityLog
    from extensions import db
    from services.action_log import record_action

    with app.app_context():
        record_action(
            "hi_removed",
            trigger="manual",
            series_id=1,
            subject_title="Hell's Paradise",
            language="de",
            file_path="/m/HP/S01/e1.de.ass",
            undo_kind="sub_bak",
            undo_ref="/m/HP/S01/.sublarr/backups/e1.de.bak.ass",
            undo_expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        record_action("downloaded", trigger="schedule", series_id=2, subject_title="Frieren")
        record_action("searched", trigger="schedule", params={"found": 3})
        record_action("trashed", trigger="manual", series_id=1, subject_title="Hell's Paradise")
        old = record_action("downloaded", trigger="webhook", series_id=2, subject_title="Frieren")
        row = db.session.get(ActivityLog, old)
        row.created_at = datetime(2025, 1, 1, tzinfo=UTC)
        db.session.commit()


def _get(client, query=""):
    resp = client.get(f"/api/v1/activity{query}")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def test_list_shape_and_order(client):
    _seed(client.application)
    body = _get(client)
    assert body["total"] == 5 and body["page"] == 1 and body["total_pages"] == 1
    first = body["data"][0]
    assert first["action"] == "trashed"
    assert first["group"] == "delete"
    for key in (
        "id",
        "event_type",
        "file_path",
        "status",
        "details",
        "created_at",
        "trigger",
        "job_id",
        "subject_title",
        "series_id",
        "movie_id",
        "episode_id",
        "standalone_series_id",
        "standalone_movie_id",
        "instance_name",
        "language",
        "summary_key",
        "params",
        "undo",
    ):
        assert key in first, key
    hi = next(r for r in body["data"] if r["action"] == "hi_removed")
    assert hi["undo"]["kind"] == "sub_bak"
    assert hi["undo"]["available"] is True
    assert hi["undo"]["expires_at"]
    searched = next(r for r in body["data"] if r["action"] == "searched")
    assert searched["undo"] is None
    assert searched["params"] == {"found": 3}


def test_filters(client):
    _seed(client.application)
    assert [r["action"] for r in _get(client, "?group=cleanup")["data"]] == ["hi_removed"]
    assert _get(client, "?group=cleanup,delete")["total"] == 2
    assert _get(client, "?series_id=2")["total"] == 2
    assert _get(client, "?trigger=schedule")["total"] == 2
    assert _get(client, "?trigger=schedule,webhook")["total"] == 3
    assert _get(client, "?action=downloaded")["total"] == 2
    assert _get(client, "?q=hell")["total"] == 2
    assert _get(client, "?q=100%25")["total"] == 0  # LIKE wildcards are literal
    assert _get(client, "?until=2025-06-01T00:00:00Z")["total"] == 1
    assert _get(client, "?since=2025-06-01")["total"] == 4
    paged = _get(client, "?per_page=2&page=2")
    assert len(paged["data"]) == 2 and paged["total_pages"] == 3


def test_legacy_type_filter_still_works(client):
    _seed(client.application)
    assert _get(client, "?type=download")["total"] == 2
    assert _get(client, "?type=search")["total"] == 1


def test_bad_filters_are_400(client):
    for q in ("?group=nope", "?trigger=cron", "?since=yesterday", "?series_id=x", "?type=nope"):
        assert client.get(f"/api/v1/activity{q}").status_code == 400, q


def test_facets(client):
    _seed(client.application)
    resp = client.get("/api/v1/activity/facets")
    assert resp.status_code == 200
    body = resp.get_json()
    groups = {g["group"]: g["count"] for g in body["groups"]}
    assert groups == {"cleanup": 1, "download": 2, "scan": 1, "delete": 1}
    triggers = {t["trigger"]: t["count"] for t in body["triggers"]}
    assert triggers == {"manual": 2, "schedule": 2, "webhook": 1}
    series = {s["series_id"]: (s["title"], s["count"]) for s in body["series"]}
    assert series == {1: ("Hell's Paradise", 2), 2: ("Frieren", 2)}
    assert {"action": "downloaded", "group": "download", "count": 2} in body["actions"]
    assert set(body["all_groups"]) >= {"download", "other"}
