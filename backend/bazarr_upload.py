"""Bounded input handling for the Bazarr migration wizard."""

import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from archive_utils import safe_extract_zip_member_to, safe_read_zip_member
from bazarr_migrator import migrate_bazarr_db, parse_bazarr_config, planned_config_entries

MIB = 1024 * 1024
MAX_UPLOAD = 256 * MIB
MAX_DATABASE = 512 * MIB
MAX_CONFIG = 2 * MIB
SQLITE_MAGIC = b"SQLite format 3\0"
LIVE_DATABASE = "This copy has pending SQLite changes. Use System → Backups → Backup Now in Bazarr and upload the new ZIP."
INVALID_DATABASE = "Cannot read this Bazarr database. Upload a fresh Bazarr backup ZIP."
AMBIGUOUS = "Multiple Bazarr databases found. Upload one backup at a time."


def _parse(raw, name):
    if len(raw) > MAX_CONFIG:
        raise ValueError("Bazarr configuration is too large (2 MiB limit).")
    result = parse_bazarr_config(raw.decode("utf-8-sig"), name)
    if not result.get("raw"):
        raise ValueError("No importable Bazarr settings found")
    for section in ("sonarr", "radarr", "general"):
        if any(
            isinstance(v, (list, dict))
            for k, v in result.get(section, {}).items()
            if section != "general" or k.startswith("opensubtitles_")
        ):
            raise ValueError("Invalid Bazarr configuration.")
    for key, value, _ in planned_config_entries(result):
        if not key.endswith("_url"):
            continue
        try:
            url = urlsplit(value)
            if (
                url.username is not None
                or url.query
                or url.fragment
                or not url.hostname
                or url.port == 0
            ):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Invalid Bazarr configuration.") from exc
    return result


def _read_archive(stream, target, configs):
    with zipfile.ZipFile(stream) as z:
        names = {}
        for info in z.infolist():
            name = info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if name in ("bazarr.db-wal", "bazarr.db-journal") and info.file_size:
                raise ValueError(LIVE_DATABASE)
            if name in ("bazarr.db", "config.yaml", "config.yml", "config.ini"):
                if name in names:
                    raise ValueError(
                        AMBIGUOUS
                        if name == "bazarr.db"
                        else "Multiple copies of the Bazarr configuration found."
                    )
                names[name] = info.filename
        if not names:
            raise ValueError("No importable Bazarr settings found")
        for name, path in names.items():
            if name == "bazarr.db":
                if target.exists():
                    raise ValueError(AMBIGUOUS)
                safe_extract_zip_member_to(z, path, str(target), max_bytes=MAX_DATABASE)
            else:
                configs.append(
                    (_parse(safe_read_zip_member(z, path, max_bytes=MAX_CONFIG), name), name)
                )


def read_uploads(uploads):
    """Use a fixed private temporary path, never a path from the archive."""
    configs = []
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "bazarr.db"
        try:
            for upload in uploads:
                name = (upload.filename or "").lower()
                prefix = upload.stream.read(len(SQLITE_MAGIC))
                upload.stream.seek(0)
                if name.endswith(".zip") or prefix.startswith(b"PK\x03\x04"):
                    _read_archive(upload.stream, target, configs)
                elif name.endswith(("-wal", "-journal")):
                    raise ValueError(LIVE_DATABASE)
                elif name.endswith((".db", ".sqlite", ".sqlite3")) or prefix == SQLITE_MAGIC:
                    if target.exists():
                        raise ValueError(AMBIGUOUS)
                    with target.open("xb") as f:
                        shutil.copyfileobj(upload.stream, f, length=MIB)
                else:
                    configs.append((_parse(upload.stream.read(MAX_CONFIG + 1), name), name))
        except (zipfile.BadZipFile, RuntimeError, zlib.error, EOFError) as exc:
            raise ValueError("Cannot read this ZIP. Upload an unencrypted Bazarr backup.") from exc
        if not target.exists():
            return configs, {}
        try:
            with target.open("rb") as f:
                if f.read(len(SQLITE_MAGIC)) != SQLITE_MAGIC:
                    raise ValueError(INVALID_DATABASE)
            data = migrate_bazarr_db(str(target), for_upload=True)
        except sqlite3.Error as exc:
            raise ValueError(INVALID_DATABASE) from exc
        if not data.get("recognized"):
            raise ValueError(INVALID_DATABASE)
        return configs, data
