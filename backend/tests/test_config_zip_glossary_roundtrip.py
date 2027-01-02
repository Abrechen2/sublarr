"""The config ZIP must bring every glossary entry back as it was."""

import io
import json
import zipfile

import pytest
import sqlalchemy as sa

FIELDS = (
    "series_id",
    "source_term",
    "target_term",
    "notes",
    "term_type",
    "confidence",
    "approved",
    "target_language",
)


def _rows(client):
    with client.application.app_context():
        return _read_rows()


def _read_rows():
    from db.models.translation import GlossaryEntry
    from extensions import db

    db.session.expire_all()
    rows = db.session.execute(sa.select(GlossaryEntry).order_by(GlossaryEntry.source_term))
    return [tuple(getattr(r, f) for f in FIELDS) for r in rows.scalars()]


def _clear():
    from db.models.translation import GlossaryEntry
    from extensions import db

    db.session.execute(sa.delete(GlossaryEntry))
    db.session.commit()


def _import(client, raw: bytes):
    return client.post(
        "/api/v1/api-keys/import",
        data={"file": (io.BytesIO(raw), "export.zip")},
        content_type="multipart/form-data",
    )


def _zip(glossary) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("glossary.json", json.dumps(glossary))
    return buf.getvalue()


def test_round_trip_keeps_every_field(client):
    from db.translation import add_glossary_entry

    with client.application.app_context():
        add_glossary_entry(None, "a-global", "Global", "note")
        add_glossary_entry(12, "b-german", "Ort", term_type="place", target_language="de")
        add_glossary_entry(
            12, "c-pending", "Name", term_type="character", confidence=0.4, approved=0
        )
        add_glossary_entry(-3, "d-standalone", "Solo")
    before = _rows(client)
    assert len(before) == 4

    exported = client.post("/api/v1/api-keys/export")
    assert exported.status_code == 200
    with client.application.app_context():
        _clear()
    response = _import(client, exported.data)

    assert response.status_code == 200
    assert response.get_json()["glossary_imported"] == 4
    assert _rows(client) == before


def test_archive_without_the_newer_fields_gets_the_defaults(client):
    old = [
        {"id": 1, "series_id": None, "source_term": "a", "target_term": "A", "notes": ""},
        {"id": 2, "series_id": 7, "source_term": "b", "target_term": "B", "notes": "n"},
    ]
    assert _import(client, _zip(old)).get_json()["glossary_imported"] == 2
    assert _rows(client) == [
        (None, "a", "A", "", "other", None, 1, None),
        (7, "b", "B", "n", "other", None, 1, None),
    ]


@pytest.mark.parametrize("entry", [{}, {"series_id": 0}])
def test_entry_without_a_series_is_global(client, entry):
    _import(client, _zip([{**entry, "source_term": "a", "target_term": "A"}]))
    assert [r[0] for r in _rows(client)] == [None]


def test_invalid_entry_is_skipped_and_the_rest_imported(client):
    bad = [
        {"source_term": "bad-id", "target_term": "x", "series_id": "abc"},
        {"source_term": "bad-flag", "target_term": "x", "approved": "maybe"},
        {"source_term": "bad-conf", "target_term": "x", "confidence": [1]},
        {"source_term": "bad-lang", "target_term": "x", "target_language": 5},
        {"source_term": "", "target_term": "x"},
    ]
    good = {"source_term": "good", "target_term": "Gut"}
    response = _import(client, _zip([*bad, good]))
    assert response.status_code == 200
    assert response.get_json()["glossary_imported"] == 1
    assert [r[1] for r in _rows(client)] == ["good"]
