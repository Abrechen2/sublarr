"""Read-only access to a Bazarr SQLite database.

Extracted from bazarr_migrator.py. Provides:

- migrate_bazarr_db(path)      — extract profiles/blacklist/settings/history/shows/movies
- generate_mapping_report(path) — per-table inventory for UI preview (secrets masked)

All connections are opened in SQLite read-only URI mode; caller-facing
functions never mutate the source DB. Warnings (missing tables, schema
drift) are collected into the returned dict rather than raised.
"""

import json
import re
import sqlite3

_VALID_TABLE_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# Fields that may contain sensitive data and should be masked in reports
_SENSITIVE_FIELDS = {"apikey", "api_key", "password", "token", "secret"}


def _validate_table_name(name: str) -> None:
    """Raise ValueError if name is not a valid SQL identifier."""
    if not _VALID_TABLE_NAME.match(name):
        raise ValueError(f"Invalid table name: {name!r}")


def _get_table_info(conn: sqlite3.Connection, table_name: str) -> list:
    """Get column names for a table via PRAGMA table_info.

    Returns:
        List of column name strings, or empty list if table does not exist.
    """
    try:
        _validate_table_name(table_name)
        cursor = conn.execute(f"PRAGMA table_info({table_name})")  # sql-identifiers-only
        return [row[1] for row in cursor]
    except ValueError:
        return []
    except sqlite3.OperationalError:
        return []


def _read_language_profiles(conn: sqlite3.Connection, warnings: list) -> list:
    """Basic profiles have an item list. Enhanced profiles nest items under groups."""
    profiles = []
    if not _get_table_info(conn, "table_languages_profiles"):
        warnings.append("Language profile table not found.")
        return profiles
    for row in conn.execute("SELECT * FROM table_languages_profiles"):
        if len(profiles) >= 2000:
            raise ValueError("Too many language profiles in this backup.")
        record = dict(row)
        if len(str(record.get("items") or "")) > 65536 or len(str(record.get("name") or "")) > 512:
            raise ValueError("Invalid Bazarr profile data.")
        profile = {
            "name": str(record.get("name") or "").strip(),
            "profile_id": record.get("profileId", record.get("id")),
            "cutoff": record.get("cutoff"),
            "must_contain": record.get("mustContain"),
            "must_not_contain": record.get("mustNotContain"),
            "languages": [],
        }
        try:
            items = json.loads(record.get("items") or "[]")
            if isinstance(items, dict):
                groups = items["groups"]
                if not isinstance(groups, list) or not all(
                    isinstance(g, dict) and isinstance(g.get("items"), list) for g in groups
                ):
                    raise ValueError
                profile["groups"] = groups
                items = [item for group in groups for item in group["items"]]
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ValueError
            profile["languages"] = items
        except (ValueError, TypeError, KeyError, RecursionError):
            warnings.append("Could not parse a language profile.")
        profiles.append(profile)
    return profiles


def _read_blacklist(conn: sqlite3.Connection, warnings: list) -> list:
    """Episode and movie blocks share Sublarr's provider + subtitle ID namespace."""
    entries = []
    for table in ("table_blacklist", "table_blacklist_movie"):
        if not _get_table_info(conn, table):
            continue
        # Table and column names are literals from this module, never backup content.
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        for row in conn.execute(f"SELECT * FROM {table}"):  # sql-identifiers-only
            if len(entries) >= 100000:
                raise ValueError("Too many blacklist entries in this backup.")
            record = dict(row)
            entries.append(
                {
                    "provider": record.get("provider", ""),
                    "subtitle_id": record.get("subs_id", ""),
                    "language": record.get("language", ""),
                    "timestamp": record.get("timestamp", ""),
                }
            )
    return entries


def _read_import_rows(conn, result):
    """For uploads, skip file paths, titles and history payloads, even on large libraries."""
    for key, table, column in (
        ("shows", "table_shows", "sonarrSeriesId"),
        ("movies", "table_movies", "radarrId"),
    ):
        fields = _get_table_info(conn, table)
        result[key + "_count"] = 0
        if not fields:
            continue
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        result[key + "_count"] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[
            0
        ]  # sql-identifiers-only
        if not {"profileId", column}.issubset(fields):
            continue
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        rows = conn.execute(
            f"SELECT {column},profileId FROM {table} WHERE profileId IS NOT NULL"
        )  # sql-identifiers-only
        for row in rows:
            if len(result[key]) >= 100000:
                raise ValueError("Too many profile assignments in this backup.")
            result[key].append(dict(row))
    result["history_count"] = sum(
        # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # sql-identifiers-only
        for table in ("table_history", "table_history_movie")
        if _get_table_info(conn, table)
    )


def _read_settings_table(conn: sqlite3.Connection, table_name: str, warnings: list) -> dict:
    """Read a Bazarr settings table (Sonarr or Radarr)."""
    try:
        _validate_table_name(table_name)
        cursor = conn.execute(f"SELECT * FROM {table_name} LIMIT 1")  # sql-identifiers-only
        row = cursor.fetchone()
        if row:
            return dict(row)
    except ValueError as exc:
        warnings.append(str(exc))
    except sqlite3.OperationalError as exc:
        warnings.append(f"{table_name} not found: {exc}")
    return {}


def _read_history(conn: sqlite3.Connection, warnings: list) -> list:
    """Read download history from Bazarr database.

    Reads the most recent 1000 entries from table_history.
    Uses column discovery to handle schema differences across Bazarr versions.

    Returns:
        List of history entry dicts.
    """
    history = []
    columns = _get_table_info(conn, "table_history")
    if not columns:
        warnings.append("table_history not found or has no columns")
        return history

    target_fields = ["provider", "score", "subs_id", "video_path", "language", "timestamp"]
    select_fields = [f for f in target_fields if f in columns]
    if not select_fields:
        warnings.append("table_history has none of the expected columns")
        return history

    order_col = "timestamp" if "timestamp" in columns else select_fields[0]

    try:
        query = f"SELECT {', '.join(select_fields)} FROM table_history ORDER BY {order_col} DESC LIMIT 1000"
        cursor = conn.execute(query)
        for row in cursor:
            row_dict = dict(zip(select_fields, row))
            history.append({f: row_dict.get(f, "") for f in target_fields})
    except sqlite3.OperationalError as exc:
        warnings.append(f"Failed to read table_history: {exc}")

    return history


def _read_shows(conn: sqlite3.Connection, warnings: list) -> list:
    """Read show entries from Bazarr database.

    Extracts title, path, profileId, audio_language, and sonarrSeriesId
    from table_shows. Uses column discovery for version tolerance.

    Returns:
        List of show dicts.
    """
    shows = []
    columns = _get_table_info(conn, "table_shows")
    if not columns:
        warnings.append("table_shows not found or has no columns")
        return shows

    target_fields = ["title", "path", "profileId", "audio_language", "sonarrSeriesId"]
    select_fields = [f for f in target_fields if f in columns]
    if not select_fields:
        warnings.append("table_shows has none of the expected columns")
        return shows

    try:
        query = f"SELECT {', '.join(select_fields)} FROM table_shows"
        cursor = conn.execute(query)
        for row in cursor:
            row_dict = dict(zip(select_fields, row))
            shows.append({f: row_dict.get(f, "") for f in target_fields})
    except sqlite3.OperationalError as exc:
        warnings.append(f"Failed to read table_shows: {exc}")

    return shows


def _read_movies(conn: sqlite3.Connection, warnings: list) -> list:
    """Read movie entries from Bazarr database.

    Extracts title, path, profileId, audio_language, radarrId, and tmdbId
    from table_movies. Uses column discovery for version tolerance.

    Returns:
        List of movie dicts.
    """
    movies = []
    columns = _get_table_info(conn, "table_movies")
    if not columns:
        warnings.append("table_movies not found or has no columns")
        return movies

    target_fields = ["title", "path", "profileId", "audio_language", "radarrId", "tmdbId"]
    select_fields = [f for f in target_fields if f in columns]
    if not select_fields:
        warnings.append("table_movies has none of the expected columns")
        return movies

    try:
        query = f"SELECT {', '.join(select_fields)} FROM table_movies"
        cursor = conn.execute(query)
        for row in cursor:
            row_dict = dict(zip(select_fields, row))
            movies.append({f: row_dict.get(f, "") for f in target_fields})
    except sqlite3.OperationalError as exc:
        warnings.append(f"Failed to read table_movies: {exc}")

    return movies


def migrate_bazarr_db(db_path: str, *, for_upload: bool = False) -> dict:
    """Read a Bazarr SQLite database and extract relevant data.

    Opens the database read-only. Extracts:
    - Language profiles from table_languages_profiles
    - Blacklist entries from table_blacklist
    - Sonarr connection settings from table_settings_sonarr
    - Radarr connection settings from table_settings_radarr

    Args:
        db_path: Path to the Bazarr SQLite database file.

    Returns:
        Dict with profiles, blacklist, sonarr_config, radarr_config, and warnings.
    """
    result = {
        "profiles": [],
        "blacklist": [],
        "sonarr_config": {},
        "radarr_config": {},
        "history": [],
        "shows": [],
        "movies": [],
        "warnings": [],
    }

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        result["warnings"].append(f"Cannot open database: {exc}")
        return result

    try:
        if for_upload:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
            names = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            result["recognized"] = bool(
                names & {"table_languages_profiles", "table_blacklist", "table_blacklist_movie"}
            )
            # Uploaded application data must be ordinary tables. Do not query
            # similarly named views supplied by a different application.
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='view' AND name LIKE 'table_%'"
            ).fetchone():
                raise sqlite3.DatabaseError("Unexpected view")
            if not result["recognized"]:
                return result
            if conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("Invalid SQLite snapshot")
        # Read language profiles
        result["profiles"] = _read_language_profiles(conn, result["warnings"])

        # Read blacklist
        result["blacklist"] = _read_blacklist(conn, result["warnings"])

        if for_upload:
            _read_import_rows(conn, result)
            if not result["profiles"] and not result["blacklist"]:
                result["warnings"].append(
                    "No profiles or blocks found. If expected, use a fresh Bazarr backup."
                )
            return result
        # Pre-1.0 Bazarr kept connections in these tables; 1.x keeps them in
        # config.yaml and has no such tables, so a miss is not worth a warning
        # (every current bazarr.db would show two).
        result["sonarr_config"] = _read_settings_table(conn, "table_settings_sonarr", [])
        result["radarr_config"] = _read_settings_table(conn, "table_settings_radarr", [])

        # Read history, shows, movies
        result["history"] = _read_history(conn, result["warnings"])
        result["shows"] = _read_shows(conn, result["warnings"])
        result["movies"] = _read_movies(conn, result["warnings"])
    finally:
        conn.close()

    return result


def generate_mapping_report(db_path: str) -> dict:
    """Generate a detailed mapping report of a Bazarr database.

    Opens the database read-only and inventories all tables, providing
    per-table row counts and column lists, without returning private row contents.
    Also generates a migration summary and compatibility information.

    Args:
        db_path: Path to the Bazarr SQLite database file.

    Returns:
        Dict with tables_found, table_details, migration_summary,
        compatibility, and warnings.
    """
    report = {
        "tables_found": [],
        "table_details": {},
        "migration_summary": {
            "profiles_count": 0,
            "blacklist_count": 0,
            "shows_count": 0,
            "movies_count": 0,
            "history_count": 0,
            "has_sonarr_config": False,
            "has_radarr_config": False,
        },
        "compatibility": {
            "bazarr_version": "",
            "schema_version": "",
        },
        "warnings": [],
    }

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        report["warnings"].append(f"Cannot open database: {exc}")
        return report

    try:
        # Discover all tables
        try:
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            report["tables_found"] = [row[0] for row in cursor]
        except sqlite3.DatabaseError:
            report["warnings"].append("Cannot read the Bazarr table list.")
            return report

        # Per-table details
        for table_name in report["tables_found"]:
            detail = {"row_count": 0, "columns": [], "sample_row": None}

            try:
                _validate_table_name(table_name)
            except ValueError:
                report["warnings"].append(f"Skipped table with invalid name: {table_name!r}")
                continue

            columns = _get_table_info(conn, table_name)
            detail["columns"] = columns

            try:
                count_cursor = conn.execute(
                    f"SELECT COUNT(*) FROM [{table_name}]"
                )  # sql-identifiers-only
                detail["row_count"] = count_cursor.fetchone()[0]
            except sqlite3.OperationalError:
                pass

            # Keep the nullable sample_row field for older clients. An inventory does
            # not need credentials, private paths or binary ffprobe cache payloads.
            report["table_details"][table_name] = detail

        # Migration summary counts
        profiles_detail = report["table_details"].get("table_languages_profiles", {})
        report["migration_summary"]["profiles_count"] = profiles_detail.get("row_count", 0)

        blacklist_detail = report["table_details"].get("table_blacklist", {})
        report["migration_summary"]["blacklist_count"] = blacklist_detail.get(
            "row_count", 0
        ) + report["table_details"].get("table_blacklist_movie", {}).get("row_count", 0)

        shows_detail = report["table_details"].get("table_shows", {})
        report["migration_summary"]["shows_count"] = shows_detail.get("row_count", 0)

        movies_detail = report["table_details"].get("table_movies", {})
        report["migration_summary"]["movies_count"] = movies_detail.get("row_count", 0)

        history_detail = report["table_details"].get("table_history", {})
        report["migration_summary"]["history_count"] = history_detail.get("row_count", 0) + report[
            "table_details"
        ].get("table_history_movie", {}).get("row_count", 0)

        sonarr_detail = report["table_details"].get("table_settings_sonarr", {})
        report["migration_summary"]["has_sonarr_config"] = sonarr_detail.get("row_count", 0) > 0

        radarr_detail = report["table_details"].get("table_settings_radarr", {})
        report["migration_summary"]["has_radarr_config"] = radarr_detail.get("row_count", 0) > 0

        # Compatibility: try to read Bazarr version info
        try:
            general_detail = report["table_details"].get("table_settings_general", {})
            if general_detail.get("row_count", 0) > 0:
                gen_cursor = conn.execute("SELECT * FROM table_settings_general LIMIT 1")
                gen_row = gen_cursor.fetchone()
                if gen_row:
                    gen_dict = dict(gen_row)
                    report["compatibility"]["bazarr_version"] = str(
                        gen_dict.get("bazarr_version", "")
                    )
                    report["compatibility"]["schema_version"] = str(
                        gen_dict.get("db_version", gen_dict.get("schema_version", ""))
                    )
        except sqlite3.OperationalError:
            pass

    finally:
        conn.close()

    return report
