"""Bazarr 1.6 backup regression tests using the public upload endpoint."""

import io
import json
import sqlite3
import zipfile

import pytest

URL = "/api/v1/api-keys/import/bazarr"
CONFIG = b"""
sonarr: {ip: sonarr, port: 8989, apikey: example}
radarr: {ip: radarr, port: 7878, apikey: example}
opensubtitlescom: {username: user, password: sample}
"""


def backup(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def send(client, data, apply=False, name="backup.zip"):
    return client.post(URL, data={"file": (io.BytesIO(data), name), "confirm": str(apply)})


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "bazarr.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE table_languages_profiles(profileId INTEGER, name TEXT, items TEXT, cutoff INTEGER, mustContain TEXT);
        CREATE TABLE table_blacklist(provider TEXT, subs_id TEXT, language TEXT);
        CREATE TABLE table_blacklist_movie(provider TEXT, subs_id TEXT, language TEXT);
        CREATE TABLE table_shows(sonarrSeriesId INTEGER, profileId INTEGER);
        CREATE TABLE table_movies(radarrId INTEGER, profileId INTEGER);
        INSERT INTO table_blacklist VALUES('example','1','de');
        INSERT INTO table_blacklist_movie VALUES('example','2','ar'),('example','1','de');
        INSERT INTO table_shows VALUES(44,8);
        INSERT INTO table_movies VALUES(44,9);
    """)
    basic = [
        {"id": 1, "language": "de"},
        {"id": 2, "language": "de", "hi": "True"},
        {"id": 3, "language": "de", "forced": "True"},
    ]
    groups = {
        "groups": [
            {"id": 11, "operator": "OR", "items": [{"language": "ja"}, {"language": "ar"}]},
            {"id": 12, "operator": "AND", "items": [{"language": "ru"}]},
        ]
    }
    db.executemany(
        "INSERT INTO table_languages_profiles VALUES (?,?,?,?,?)",
        [
            (7, "First", json.dumps([{"language": "en"}]), None, "[]"),
            (8, "Variants", json.dumps(basic), 1, "['WEB']"),
            (9, "Grouped", json.dumps(groups), 12, "[]"),
        ],
    )
    db.commit()
    db.close()
    return path.read_bytes()


def test_modern_backup_preview_apply_repeat(client, database):
    data = backup(**{"config.yaml": CONFIG, "bazarr.db": database})
    p = send(client, data).get_json()
    assert p["profiles"][-1]["languages"] == ["ja", "ar", "ru"]
    assert p["profiles"][1]["languages"] == ["de"]
    assert p["blacklist_count"] == 2
    assert p["assignments"] == {"series": 1, "movies": 1}
    assert p["warnings"]
    with client.application.app_context():
        from db.config import get_config_entry
        from db.profiles import get_all_language_profiles

        assert not get_config_entry("sonarr_url")
        assert not get_all_language_profiles()
    a = send(client, data, True).get_json()
    assert a["profiles_imported"] == 3 and a["blacklist_imported"] == 2
    assert a["assignments"] == p["assignments"]
    with client.application.app_context():
        from db.models.core import BlacklistEntry, MovieLanguageProfile, SeriesLanguageProfile
        from extensions import db

        profiles = {x["name"]: x for x in get_all_language_profiles()}
        v = profiles["Variants"]
        assert v["cutoff_language"] == "de" and v["forced_preference"] == "separate"
        assert v["hi_preference"] == "prefer" and v["must_contain"] == ["WEB"]
        assert profiles["Grouped"]["cutoff_language"] == "ru"
        assert db.session.get(SeriesLanguageProfile, ("", 44)).profile_id == v["id"]
        assert (
            db.session.get(MovieLanguageProfile, ("", 44)).profile_id == profiles["Grouped"]["id"]
        )
        assert BlacklistEntry.query.count() == 2
    again = send(client, data, True).get_json()
    assert again["profiles_imported"] == again["blacklist_imported"] == 0
    assert again["assignments"] == {"series": 0, "movies": 0}
    assert "SQL" not in str(again)


def test_does_not_assign_unscoped_ids_or_replace_existing_profiles(client, database):
    with client.application.app_context():
        from db.profiles import assign_movie_profile, create_language_profile

        ident = create_language_profile("Variants", "en", "English", ["fr"], ["French"])
        assign_movie_profile(44, ident)
    assert send(client, database, False, "bazarr.db").get_json()["assignments"] == {
        "series": 0,
        "movies": 0,
    }
    data = backup(**{"config.yaml": CONFIG, "bazarr.db": database})
    a = send(client, data, True).get_json()
    assert a["assignments"] == {"series": 0, "movies": 0}
    assert a["warnings"] and "SQL" not in str(a)


def test_reject_live_and_damaged_sources_before_config_write(client, database):
    for payload in [
        {"bazarr.db": database, "bazarr.db-wal": b"active"},
        {"bazarr.db": b"SQLite format 3\0broken"},
        {"bazarr.db": database, "old/bazarr.db": database},
        {"bazarr.db": b"truncated"},
    ]:
        r = send(client, backup(**{"config.yaml": CONFIG, **payload}), True)
        assert r.status_code == 400 and r.get_json()["error"]
        with client.application.app_context():
            from db.config import get_config_entry

            assert not get_config_entry("sonarr_url")
    assert send(client, b"SQLite format 3\0broken", name="bazarr.db").status_code == 400


def test_select_bazarr_and_do_not_leak_parse_errors(client, database):
    data = backup(**{"cache/other.db": b"irrelevant", "db/bazarr.db": database})
    assert send(client, data).get_json()["blacklist_count"] == 2
    r = send(client, b"login: [ private-test-content", name="config.yaml")
    assert r.status_code == 400 and "private-test-content" not in r.get_data(as_text=True)


def test_only_this_route_can_stream_large_files(client, database, monkeypatch):
    monkeypatch.setitem(client.application.config, "MAX_CONTENT_LENGTH", 1024)
    assert send(client, database, name="bazarr.db").status_code == 200
    assert client.application.config["MAX_CONTENT_LENGTH"] == 1024


def test_config_does_not_get_rewritten_on_retry(client):
    first = send(client, CONFIG, True, "config.yaml").get_json()
    assert first["config_imported"] == 6
    again = send(client, CONFIG, True, "config.yaml").get_json()
    assert again["config_imported"] == 0 and again["unchanged"] == 6


def test_a_late_failure_rolls_back_connections_and_profiles(client, database, monkeypatch):
    from db.config import get_config_entry
    from db.profiles import get_all_language_profiles
    from db.repositories.profiles import ProfileRepository

    original = ProfileRepository.create_profile

    def fail(repo, **kw):
        original(repo, **kw)
        repo.session.flush()
        raise RuntimeError("internal detail")

    monkeypatch.setattr(ProfileRepository, "create_profile", fail)
    data = backup(**{"config.yaml": CONFIG, "bazarr.db": database})
    r = send(client, data, True)
    assert r.status_code == 500 and "internal detail" not in r.get_data(as_text=True)
    with client.application.app_context():
        assert not get_config_entry("sonarr_url")
        assert not get_all_language_profiles()


def test_report_counts_movie_blocks_and_preview_identifies_lossy_profiles(
    client, database, tmp_path
):
    from bazarr_db_reader import generate_mapping_report

    r = generate_mapping_report(str(tmp_path / "bazarr.db"))
    assert r["migration_summary"]["blacklist_count"] == 3
    preview = send(client, database, name="bazarr.db").get_json()
    assert preview["review_profiles"] == ["Variants", "Grouped"]


def test_explicit_instances_do_not_receive_foreign_assignments(client, database, monkeypatch):
    from config import get_settings

    with client.application.app_context():
        monkeypatch.setattr(
            get_settings(),
            "sonarr_instances_json",
            '[{"name":"Another","url":"https://other.invalid"}]',
        )
    data = backup(**{"config.yaml": CONFIG, "bazarr.db": database})
    p = send(client, data).get_json()
    assert p["assignments"] == {"series": 0, "movies": 1}
    assert not any(e["key"].startswith("sonarr_") for e in p["config_entries"])


def test_report_is_json_safe_and_omits_private_row_contents(tmp_path):
    from bazarr_db_reader import generate_mapping_report

    path = tmp_path / "bazarr.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE table_movies(title TEXT, ffprobe_cache BLOB)")
        conn.execute("INSERT INTO table_movies VALUES (?, ?)", ("private-title", b"\x80"))
    report = generate_mapping_report(str(path))
    assert report["migration_summary"]["movies_count"] == 1
    assert "private-title" not in json.dumps(report)
    assert report["table_details"]["table_movies"]["sample_row"] is None


def test_reject_configs_with_ambiguous_connections_and_unsafe_mixing(client, database):
    for settings in [
        b"sonarr: {ip: 'user:example@sonarr', apikey: sample}",
        b"sonarr: {ip: sonarr, port: invalid, apikey: sample}",
        b"sonarr: {ip: [one,two], apikey: sample}",
    ]:
        r = send(client, settings, name="config.yaml")
        assert r.status_code == 400
        assert "example" not in r.get_data(as_text=True)
    pack = backup(
        **{"config.yaml": CONFIG, "old/config.ini": b"[radarr]\nip=radarr", "bazarr.db": database}
    )
    assert send(client, pack, True).status_code == 400


def test_opensubtitles_file_ids_block_actual_search_results(client, tmp_path):
    from types import SimpleNamespace

    from providers.search_coordinator.scoring import _blacklisted

    path = tmp_path / "bazarr.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE table_blacklist(provider TEXT, subs_id TEXT, language TEXT);
            CREATE TABLE table_blacklist_movie(provider TEXT, subs_id TEXT, language TEXT);
            INSERT INTO table_blacklist VALUES('opensubtitlescom', '104', 'en');
            INSERT INTO table_blacklist_movie VALUES('opensubtitlescom', '175', 'de');
        """)
    r = send(client, path.read_bytes(), True, "bazarr.db")
    assert r.get_json()["blacklist_imported"] == 2
    with client.application.app_context():
        query = SimpleNamespace(file_path="/library/title.mkv")
        for value in ("104", "175", "176"):
            result = SimpleNamespace(provider_name="opensubtitles", subtitle_id=value)
            assert _blacklisted(result, query) == (value != "176")
        assert not _blacklisted(SimpleNamespace(provider_name="other", subtitle_id="104"), query)
