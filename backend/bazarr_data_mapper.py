"""Bazarr data mapping, preview, and import application.

Transforms parsed Bazarr config and database data into Sublarr format.
Handles migration preview generation, config/profile/blacklist/history import,
provider setting mapping, and batch migration orchestration.
"""

import logging
import re

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Preview & Masking
# ---------------------------------------------------------------------------


def preview_migration(config_data: dict, db_data: dict, current: dict | None = None) -> dict:
    """Generate a human-readable preview of what the migration will import.

    Args:
        config_data: Parsed config dict (from parse_bazarr_config).
        db_data: Parsed DB dict (from migrate_bazarr_db).
        current: The config entries stored today, so each planned entry can
            show what it would overwrite. Secrets are masked on both sides.

    Returns:
        Dict with sections describing each import category.
    """
    plan = _plan(config_data, db_data, current or {})
    entries = []
    for key, value, source in plan["entries"]:
        existing = str((current or {}).get(key) or "")
        entries.append(
            {
                "key": key,
                "source": source,
                "value": _mask_preview(value) if _is_secret(key) else value,
                "current_value": _mask_preview(existing)
                if existing and _is_secret(key)
                else existing,
            }
        )
    return {
        "config_entries": entries,
        "review_profiles": plan["review_profiles"],
        "profiles": [
            {"name": p["name"], "languages": p["target_langs"]} for p in plan["new_profiles"]
        ],
        "blacklist_count": len(plan["blocks"]),
        "assignments": {k: len(v) for k, v in plan["assignments"].items()},
        "unchanged": plan["unchanged"],
        "warnings": plan["warnings"],
        **{
            key + "_count": db_data.get(key + "_count", len(db_data.get(key, [])))
            for key in ("shows", "movies", "history")
        },
    }


def _mask_preview(val: str) -> str:
    """Mask a value for preview display."""
    if not val or len(val) <= 4:
        return "***"
    return val[:4] + "***"


def _is_secret(key: str) -> bool:
    return "api_key" in key or "password" in key


def _truthy(value) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def arr_url(section: dict) -> str:
    """Join Bazarr's separate host/port/ssl/base_url fields into one URL.

    ``{"url": "10.0.0.5", "port": 8989, "ssl": False, "base_url": "/sonarr"}``
    becomes ``http://10.0.0.5:8989/sonarr``. A host that already carries a
    scheme is kept as given (only the port and path are added).
    """
    host = str(section.get("url") or "").strip().rstrip("/")
    if not host:
        return ""
    if "://" in host:
        scheme, host = host.split("://", 1)
    else:
        scheme = "https" if _truthy(section.get("ssl")) else "http"
    if host.count(":") > 1 and not host.startswith("["):
        host = f"[{host}]"  # a bare IPv6 literal needs brackets before a port
    port = str(section.get("port") or "").strip()
    # "sonarr:8989" or "[::1]:8989" already carry their port.
    if port and not re.search(r"(^[^:]*|\]):\d+$", host):
        host = f"{host}:{port}"
    path = str(section.get("base_url") or "").strip().strip("/")
    return f"{scheme}://{host}/{path}" if path else f"{scheme}://{host}"


def refused_arr_urls(planned: list[tuple[str, str, str]]) -> dict[str, str]:
    """{"sonarr": reason} for every planned *arr URL the SSRF guard refuses.

    The same check PUT /config applies; preview reports it, apply skips the
    URL and its API key.
    """
    from security_utils import validate_service_url

    refused = {}
    for key, value, _source in planned:
        if key.endswith("_url"):
            ok, reason = validate_service_url(value)
            if not ok:
                refused[key[: -len("_url")]] = reason
    return refused


def planned_config_entries(config_data: dict) -> list[tuple[str, str, str]]:
    """The (key, value, source) config entries an import would write.

    Preview and apply both read this list, so what the user confirms is what
    gets written.
    """
    entries: list[tuple[str, str, str]] = []
    for arr in ("sonarr", "radarr"):
        section = config_data.get(arr) or {}
        url = arr_url(section)
        api_key = str(section.get("api_key") or "").strip()
        if url and api_key:
            source = f"Bazarr config ({arr})"
            entries.append((f"{arr}_url", url, source))
            entries.append((f"{arr}_api_key", api_key, source))

    general = config_data.get("general") or {}
    for field in ("opensubtitles_api_key", "opensubtitles_username", "opensubtitles_password"):
        value = str(general.get(field) or "").strip()
        if value:
            entries.append((field, value, "Bazarr config (opensubtitles)"))
    return entries


# ---------------------------------------------------------------------------
# Apply Migration
# ---------------------------------------------------------------------------


def _target_state(db_data, entries, refused, warnings):
    """Read existing IDs once, so a large library does not trigger a query per title."""
    from flask import has_app_context

    settings = None
    existing = {}
    assigned = {"series": {}, "movies": {}}
    blocked = set()
    if has_app_context():
        from sqlalchemy import select

        from config import get_settings
        from db.models.core import BlacklistEntry, MovieLanguageProfile, SeriesLanguageProfile
        from db.profiles import get_all_language_profiles
        from extensions import db

        settings = get_settings()
        for arr in ("sonarr", "radarr"):
            if not any(k == arr + "_url" for k, _, _ in entries):
                continue
            if getattr(settings, arr + "_instances_json", "") not in ("", None, "[]"):
                refused[arr] = "instances"
                warnings.append(
                    "Managed instances already exist. Their connections and assignments were kept."
                )
        if db_data.get("profiles"):
            existing = {p["name"]: p for p in get_all_language_profiles()}
        if db_data.get("shows"):
            assigned["series"] = dict(
                db.session.execute(
                    select(
                        SeriesLanguageProfile.sonarr_series_id, SeriesLanguageProfile.profile_id
                    ).where(SeriesLanguageProfile.instance_name == "")
                ).all()
            )
        if db_data.get("movies"):
            assigned["movies"] = dict(
                db.session.execute(
                    select(
                        MovieLanguageProfile.radarr_movie_id, MovieLanguageProfile.profile_id
                    ).where(MovieLanguageProfile.instance_name == "")
                ).all()
            )
        if db_data.get("blacklist"):
            blocked = set(
                db.session.execute(
                    select(BlacklistEntry.provider_name, BlacklistEntry.subtitle_id)
                ).all()
            )

    return settings, existing, assigned, blocked


def _profile_plan(db_data, existing, warnings):
    from bazarr_profiles import profile_fields, same_profile

    # Resolve source IDs only after checking whether a matching profile can be reused.
    names = set()
    review_profiles = []
    new_profiles = []
    profile_ids = {}
    source_ids = {}
    unchanged = 0
    for p in db_data.get("profiles", []):
        before = len(warnings)
        fields = profile_fields(p, warnings)
        if not fields:
            continue
        name = fields["name"]
        if len(warnings) > before:
            review_profiles.append(name)
        if name in names:
            raise ValueError("Duplicate profile names in this backup.")
        names.add(name)
        if name in existing:
            if not same_profile(existing[name], fields):
                warnings.append(
                    "A profile with the same name has different settings. It and its assignments were kept."
                )
                review_profiles.append(name)
                continue
            profile_ids[name] = existing[name]["id"]
            unchanged += 1
        else:
            new_profiles.append(fields)
        if p.get("profile_id") is not None:
            source_id = str(p["profile_id"])
            if source_id in source_ids:
                raise ValueError("Invalid Bazarr profile data.")
            source_ids[source_id] = name

    return new_profiles, profile_ids, source_ids, list(dict.fromkeys(review_profiles)), unchanged


def _assignment_plan(
    db_data, values, current, settings, assigned, source_ids, profile_ids, warnings
):
    """Only import positive IDs into a matching single-instance connection."""
    unchanged = 0
    assignments = {"series": {}, "movies": {}}
    for key, table, column, arr in (
        ("series", "shows", "sonarrSeriesId", "sonarr"),
        ("movies", "movies", "radarrId", "radarr"),
    ):
        rows = db_data.get(table, [])
        if not rows:
            continue
        url = values.get(arr + "_url")
        previous = current.get(arr + "_url") or getattr(settings, arr + "_url", "")
        if not url or (previous and previous.rstrip("/") != url.rstrip("/")):
            warnings.append(
                "Assignments require the matching Sonarr or Radarr connection in the same import. Unmatched assignments were skipped."
            )
            continue
        for row in rows:
            key_id = row.get(column)
            name = source_ids.get(str(row.get("profileId")))
            if not name or type(key_id) is not int or not 0 < key_id <= 2147483647:
                warnings.append(
                    "Some assignments refer to unavailable titles or profiles and were skipped."
                )
                continue
            if key_id in assigned[key]:
                if assigned[key][key_id] != profile_ids.get(name):
                    warnings.append(
                        "Existing title assignments take priority. Review conflicts in the library."
                    )
                else:
                    unchanged += 1
                continue
            if key_id in assignments[key] and assignments[key][key_id] != name:
                raise ValueError("Invalid Bazarr profile data.")
            assignments[key][key_id] = name

    return assignments, unchanged


def _block_plan(db_data, blocked, warnings):
    unchanged = 0
    blocks = []
    for entry in db_data.get("blacklist", []):
        provider = str(entry.get("provider") or "").strip()
        sub_id = str(entry.get("subtitle_id") or "").strip()
        if not provider or not sub_id:
            warnings.append("A blacklist entry without a provider or subtitle ID was skipped.")
            continue
        # Bazarr 1.6's .com adapter stores attributes.files[].file_id, just
        # like our native provider. Do not guess at other providers' IDs.
        if provider == "opensubtitlescom" and sub_id.isascii() and sub_id.isdecimal():
            provider = "opensubtitles"
        if (provider, sub_id) in blocked:
            unchanged += 1
            continue
        blocked.add((provider, sub_id))
        blocks.append(
            dict(
                provider_name=provider,
                subtitle_id=sub_id,
                language=str(entry.get("language") or ""),
            )
        )
    return blocks, unchanged


def _plan(config_data, db_data, current):
    """Build the same write set for preview and confirmation. Never accept client-side IDs."""
    warnings = [*config_data.get("warnings", []), *db_data.get("warnings", [])]
    entries = planned_config_entries(config_data)
    refused = refused_arr_urls(entries)
    for arr, reason in refused.items():
        warnings.append(f"{arr}_url will not be imported: {reason}. Set it under Settings instead.")

    settings, existing, assigned, blocked = _target_state(db_data, entries, refused, warnings)
    entries = [e for e in entries if e[0].split("_", 1)[0] not in refused]
    values = {k: v for k, v, _ in entries}
    if values.get("opensubtitles_username") and not (
        values.get("opensubtitles_api_key") or current.get("opensubtitles_api_key")
    ):
        warnings.append("OpenSubtitles also needs an API key. Add it under Providers.")

    changes = [e for e in entries if current.get(e[0]) != e[1]]
    new_profiles, profile_ids, source_ids, review_profiles, reused = _profile_plan(
        db_data, existing, warnings
    )
    assignments, kept = _assignment_plan(
        db_data, values, current, settings, assigned, source_ids, profile_ids, warnings
    )
    blocks, duplicates = _block_plan(db_data, blocked, warnings)
    unchanged = len(entries) - len(changes) + reused + kept + duplicates
    return dict(
        entries=changes,
        review_profiles=review_profiles,
        new_profiles=new_profiles,
        profile_ids=profile_ids,
        blocks=blocks,
        assignments=assignments,
        unchanged=unchanged,
        warnings=list(dict.fromkeys(warnings)),
    )


def apply_migration(config_data: dict, db_data: dict) -> dict:
    """Commit connections, profiles, assignments and blocks together or roll back all four."""
    from datetime import UTC, datetime

    from sqlalchemy import insert

    from config import reload_settings
    from db.models.core import BlacklistEntry, MovieLanguageProfile, SeriesLanguageProfile
    from db.repositories.config import ConfigRepository
    from db.repositories.profiles import ProfileRepository

    config = ConfigRepository()
    profiles = ProfileRepository()
    with profiles.batch():
        plan = _plan(config_data, db_data, config.get_all_config_entries())
        for key, value, _ in plan["entries"]:
            config.stage_config_entry(key, value)
        ids = plan["profile_ids"]
        for fields in plan["new_profiles"]:
            profiles.create_profile(**fields)
        session = profiles.session
        session.flush()
        if plan["new_profiles"]:
            ids.update({p["name"]: p["id"] for p in profiles.get_profiles()})
        for key, model, column in (
            ("series", SeriesLanguageProfile, "sonarr_series_id"),
            ("movies", MovieLanguageProfile, "radarr_movie_id"),
        ):
            rows = plan["assignments"][key]
            if rows:
                session.execute(
                    insert(model),
                    [
                        {"instance_name": "", column: i, "profile_id": ids[name]}
                        for i, name in rows.items()
                    ],
                )
        if plan["blocks"]:
            now = datetime.now(UTC)
            session.execute(
                insert(BlacklistEntry), [dict(row, added_at=now) for row in plan["blocks"]]
            )
    try:
        reload_settings(config.get_all_config_entries())
    except Exception:
        plan["warnings"].append(
            "Settings were saved but could not be reloaded. Check the connections."
        )
    return {
        "config_imported": len(plan["entries"]),
        "saved_keys": [k for k, _, _ in plan["entries"]],
        "profiles_imported": len(plan["new_profiles"]),
        "blacklist_imported": len(plan["blocks"]),
        "assignments": {k: len(v) for k, v in plan["assignments"].items()},
        "unchanged": plan["unchanged"],
        "warnings": plan["warnings"],
    }


# ---------------------------------------------------------------------------
# History Import
# ---------------------------------------------------------------------------


def import_bazarr_history(db_data: dict) -> dict:
    """Import Bazarr download history.

    Args:
        db_data: Parsed DB dict from migrate_bazarr_db

    Returns:
        Dict with counts of imported history entries
    """
    result = {
        "history_imported": 0,
        "warnings": [],
    }

    try:
        from db.repositories import add_history_entry

        history_entries = db_data.get("history", [])
        for entry in history_entries:
            try:
                # Map Bazarr history to Sublarr format
                add_history_entry(
                    file_path=entry.get("video_path", ""),
                    provider_name=entry.get("provider", "unknown"),
                    subtitle_id=entry.get("subs_id", ""),
                    language=entry.get("language", ""),
                    score=entry.get("score", 0),
                    downloaded_at=entry.get("timestamp", ""),
                )
                result["history_imported"] += 1
            except Exception as exc:
                result["warnings"].append(f"Failed to import history entry: {exc}")

    except ImportError as exc:
        result["warnings"].append(f"History import unavailable: {exc}")

    return result


# ---------------------------------------------------------------------------
# Provider Settings Mapping
# ---------------------------------------------------------------------------

# Bazarr provider name -> Sublarr provider name mapping
_PROVIDER_MAP = {
    "opensubtitles": "OpenSubtitles",
    "addic7ed": "Addic7ed",
    "podnapisi": "Podnapisi",
    "legendasdivx": "LegendasDivx",
    "subscenter": "SubsCenter",
    "thesubdb": "TheSubDB",
    "tvsubtitles": "TVSubtitles",
}


def map_bazarr_provider_settings(config_data: dict) -> dict:
    """Map Bazarr provider settings to Sublarr provider configuration.

    Args:
        config_data: Parsed config dict from parse_bazarr_config

    Returns:
        Dict with provider mappings and settings
    """
    result = {
        "provider_mappings": {},
        "settings_imported": 0,
        "warnings": [],
    }

    general = config_data.get("general", {})

    # Map OpenSubtitles settings
    if general.get("opensubtitles_api_key"):
        result["provider_mappings"]["OpenSubtitles"] = {
            "api_key": general["opensubtitles_api_key"],
            "username": general.get("opensubtitles_username"),
            "password": general.get("opensubtitles_password"),
        }
        result["settings_imported"] += 1

    # Map other provider settings (if available in config)
    for bazarr_name, sublarr_name in _PROVIDER_MAP.items():
        if bazarr_name == "opensubtitles":
            continue  # Already handled

        # Check for provider-specific settings in config
        provider_key = f"{bazarr_name}_api_key"
        if general.get(provider_key):
            result["provider_mappings"][sublarr_name] = {
                "api_key": general[provider_key],
            }
            result["settings_imported"] += 1

    return result


# ---------------------------------------------------------------------------
# Batch Migration
# ---------------------------------------------------------------------------


def batch_migrate_bazarr_instances(instances: list[dict]) -> dict:
    """Batch migrate multiple Bazarr instances.

    Args:
        instances: List of dicts with "config_path" and/or "db_path" keys

    Returns:
        Dict with migration results for each instance
    """
    from bazarr_migrator import migrate_bazarr_db, parse_bazarr_config

    results = {
        "total": len(instances),
        "successful": 0,
        "failed": 0,
        "instances": [],
    }

    for i, instance in enumerate(instances):
        instance_result = {
            "index": i,
            "config_path": instance.get("config_path"),
            "db_path": instance.get("db_path"),
            "status": "pending",
            "error": None,
            "imported": {},
        }

        try:
            # Parse config if provided
            config_data = {}
            if instance.get("config_path"):
                with open(instance["config_path"], encoding="utf-8") as f:
                    config_content = f.read()
                config_data = parse_bazarr_config(config_content, instance["config_path"])

            # Parse DB if provided
            db_data = {}
            if instance.get("db_path"):
                db_data = migrate_bazarr_db(instance["db_path"])

            # Apply migration
            migration_result = apply_migration(config_data, db_data)

            # Import history
            if db_data:
                history_result = import_bazarr_history(db_data)
                migration_result.update(history_result)

            # Map provider settings
            provider_result = map_bazarr_provider_settings(config_data)
            migration_result["provider_mappings"] = provider_result["provider_mappings"]

            instance_result["status"] = "success"
            instance_result["imported"] = migration_result
            results["successful"] += 1

        except Exception as e:
            instance_result["status"] = "failed"
            instance_result["error"] = str(e)
            results["failed"] += 1
            logger.exception("Batch migration failed for instance %d", i)

        results["instances"].append(instance_result)

    return results
