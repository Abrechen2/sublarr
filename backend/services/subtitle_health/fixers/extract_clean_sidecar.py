"""Extract an embedded track, repair it, and write an external sidecar."""

from __future__ import annotations

import os

from services.subtitle_health.fixers.common import atomic_write_bytes, read_revision
from services.subtitle_health.fixers.repair_escapes import repair_bytes
from services.subtitle_health.raw_io import extract_track_raw, md5_bytes


def _lang2(lang: str) -> str:
    from config_language_data import normalize_language_code

    return normalize_language_code(lang or "und")


def apply(video_path: str, *, sub_index: int, codec: str, lang: str, finding_id=None) -> dict:
    from services.sidecar_lookup import is_partial, matching_sidecars
    from services.subtitle_health import store
    from subtitle_tags import valid_tag

    lang2 = _lang2(lang)
    if not valid_tag(lang2):
        return {"changed": False, "reason": "invalid language tag"}
    base, _ = os.path.splitext(video_path)
    out_path = f"{base}.{lang2}.srt"

    raw = extract_track_raw(video_path, sub_index, codec)
    fixed = repair_bytes(raw, codec)

    conflict = {
        "changed": False,
        "reason": "would overwrite foreign sidecar",
        "target_path": out_path,
    }
    previous = None
    for path, parsed in matching_sidecars(video_path, lang2, occupancy=True):
        if is_partial(parsed):
            continue
        if path != out_path:
            return conflict
        previous = read_revision(path)
        if previous is None or not _is_prior_artifact(path, md5_bytes(previous.data)):
            return conflict
    if previous is not None and read_revision(out_path) != previous:
        return conflict
    try:
        if not atomic_write_bytes(out_path, fixed, replace=previous is not None, previous=previous):
            return conflict
    except FileExistsError:
        return conflict
    fix_id = store.record_fix(
        finding_id=finding_id,
        fixer="extract_clean_sidecar",
        action="extract_clean_sidecar",
        target_path=out_path,
        trashed_original_path=None,
        original_hash="",
        fixed_hash=md5_bytes(fixed),
        reversible=False,
    )
    return {
        "changed": True,
        "fix_id": fix_id,
        "target_path": out_path,
        "status": "mitigated_by_sidecar",
    }


def _is_prior_artifact(path: str, current_hash: str) -> bool:
    """True if a prior extract_clean_sidecar manifest produced this exact file."""
    from db.models.core import SubtitleHealthFix
    from extensions import db

    try:
        rows = (
            db.session.query(SubtitleHealthFix)
            .filter_by(action="extract_clean_sidecar", target_path=path)
            .all()
        )
        return any(r.fixed_hash == current_hash for r in rows)
    except Exception:
        return False
