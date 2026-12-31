"""Wanted -> "Cleanup sidecars": trash subtitle files in languages nobody wants.

The route used to decide per wanted item. A file with two items (de and en)
was cleaned twice, each pass keeping only its own language — the de item
deleted the English sidecar, the en item the German one — and both went
through ``os.remove``. VM test of 1.14.4-rc.2: the UI's plain request left only
the video.

The decision is now made once per video file, against every language wanted
for it: the targets of all its wanted rows (whatever their status or the
selection) plus its language profile. Anything else goes to the trash, never
hard-deleted. A token that is not a recognised language code is kept.

The trash is the sidecar trash the Trash page lists and restores from: one
manifest batch per cleanup under ``.sublarr_trash/``. It used to be the remux
trash (``.sublarr/trash/<date>/``), which has no manifest — external test of
1.15.0 (2026-09-30): the file was on disk, the Trash page showed nothing.
"""

from __future__ import annotations

import glob
import logging
import os
import uuid

from services.sidecar_trash import get_batch_dir, trash_sidecar, write_manifest

logger = logging.getLogger(__name__)

_SIDECAR_FORMATS = ("ass", "srt")


def _wanted_languages(file_path: str, items_for_file: list[dict], settings) -> set[str]:
    """Canonical codes of every language wanted for ``file_path``.

    Row languages go through the same normalisation as the profile's
    (``compute_keep_langs``): a ``zh-hans`` target also keeps generic ``zh``,
    because containers tag Chinese generically, and ``und`` placeholders are
    dropped so they cannot arm the cleanup on their own.
    """
    from db.wanted import get_wanted_items_by_path
    from services.embedded_extractor import compute_keep_langs, resolve_profile_for_item

    rows = get_wanted_items_by_path(file_path) or items_for_file
    profile = resolve_profile_for_item(items_for_file[0], settings)
    wanted = [
        row.get("target_language", "")
        for row in [*rows, *items_for_file]
        if row.get("target_language")
    ]
    wanted += list(profile.get("target_languages", []) or [])
    return compute_keep_langs({"target_languages": wanted}, settings)


def _sidecar_language(sidecar: str, base: str) -> str | None:
    """Only an active file of this exact video may enter the cleanup plan."""
    from config_language_data import _REVERSE_LANGUAGE_TAGS
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(sidecar)
    if not parsed or parsed.is_backup or parsed.base != os.path.basename(base):
        return None
    return _REVERSE_LANGUAGE_TAGS.get(parsed.language)


def cleanup_wanted_sidecars(items: list[dict], *, dry_run: bool, media_path: str) -> dict:
    """Trash unwanted-language sidecars next to the files of ``items``.

    Returns ``{"deleted": [...], "kept": [...], "errors": [...], "dry_run": bool,
    "batch_id": str | None}``; in a dry run ``deleted`` lists what would be
    trashed. ``batch_id`` names the trash batch to restore from.
    """
    from config import get_settings
    from security_utils import is_safe_path

    settings = get_settings()
    by_file: dict[str, list[dict]] = {}
    for item in items:
        file_path = item.get("file_path", "")
        if file_path and os.path.exists(file_path):
            by_file.setdefault(file_path, []).append(item)

    deleted: list[str] = []
    kept: list[str] = []
    errors: list[str] = []
    batch_id = uuid.uuid4().hex
    batch_dir = get_batch_dir(media_path, batch_id)
    manifest_files: list[dict] = []

    for file_path, file_items in by_file.items():
        keep = _wanted_languages(file_path, file_items, settings)
        if not keep:
            # Without a known wanted language every sidecar would qualify.
            errors.append(f"Skipped (no wanted language known): {file_path}")
            continue

        base = os.path.splitext(file_path)[0]
        for fmt in _SIDECAR_FORMATS:
            # Escaped: "[Group] Show.S01E03" is a character class to glob.
            for sidecar in sorted(glob.glob(f"{glob.escape(base)}.*.{fmt}")):
                if not is_safe_path(sidecar, media_path):
                    errors.append(f"Skipped (path traversal): {sidecar}")
                    continue
                language = _sidecar_language(sidecar, base)
                if language is None or language in keep or os.path.islink(sidecar):
                    kept.append(sidecar)
                    continue
                if dry_run:
                    deleted.append(sidecar)
                    continue
                trashed, error = trash_sidecar(sidecar, media_path, batch_dir)
                if error:
                    errors.append(f"{sidecar}: could not be moved to the trash ({error})")
                    continue
                deleted.append(sidecar)
                manifest_files.append({"original": sidecar, "trashed": trashed})

    if manifest_files:
        write_manifest(batch_dir, batch_id, manifest_files)
        from services.action_log import record_action
        from services.action_log_undo import trash_batch_undo

        # One row per run; the trash batch restores all of it at once.
        record_action(
            "trashed",
            status="warning" if errors else "success",
            file_path=deleted[0],
            summary_key="wanted_sidecars_trashed",
            params={"count": len(deleted), "kept": len(kept)},
            details={"paths": deleted[:50], "errors": errors[:20]},
            **trash_batch_undo(batch_id),
        )

    logger.info(
        "Wanted sidecar cleanup (dry_run=%s): %d trashed, %d kept, %d errors",
        dry_run,
        len(deleted),
        len(kept),
        len(errors),
    )
    return {
        "deleted": deleted,
        "kept": kept,
        "errors": errors,
        "dry_run": dry_run,
        "batch_id": batch_id if manifest_files else None,
    }
