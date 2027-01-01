"""Dispatch a fix action against a persisted finding."""

from __future__ import annotations

import logging
import os

from services.subtitle_health import store

logger = logging.getLogger(__name__)

_SIDECAR_CODEC_BY_EXT = {".ass": "ass", ".ssa": "ass", ".vtt": "webvtt"}


def _sidecar_codec(path: str) -> str:
    return _SIDECAR_CODEC_BY_EXT.get(os.path.splitext(path)[1].lower(), "srt")


def _refresh_other_findings(finding: dict, fix_id: int | None) -> None:
    """Our own fix must not make the file's other findings look outdated.

    Only when the file still is exactly what the fix wrote: after any other
    change the remaining findings have to be refused until the next scan.
    """
    from services.subtitle_health.fixers.rollback import matches_digest

    fix = store.get_fix(fix_id) if fix_id is not None else None
    path, fixed = finding["target_path"], (fix or {}).get("fixed_hash")
    if fixed and fix["target_path"] == path and matches_digest(path, fixed):
        store.refresh_raw_hash(path, finding.get("raw_hash"), fixed)


def apply_fix(finding_id: int, action: str, opts: dict | None = None, instance=store._ANY) -> dict:
    """Apply ``action`` to a finding; one of another instance than ``instance`` is not found."""
    opts = opts or {}
    finding = store.get_finding(finding_id, instance=instance)
    if not finding:
        return {"changed": False, "reason": "finding not found"}

    path = finding["target_path"]
    kind = finding["target_kind"]
    lang = finding.get("lang", "und")
    sub_index = finding.get("stream_index")

    if kind == "sidecar":
        from services.subtitle_health.fixers.common import link_refusal

        if refusal := link_refusal(path):
            return {"changed": False, "reason": refusal}
    if kind == "sidecar" and finding.get("raw_hash"):
        from services.subtitle_health.fixers.rollback import matches_digest

        if not matches_digest(path, finding["raw_hash"]):
            return {"changed": False, "reason": "subtitle changed since the scan"}

    try:
        if action == "repair_escapes":
            from services.subtitle_health.fixers import repair_escapes

            res = repair_escapes.apply_to_sidecar(path, _sidecar_codec(path), finding_id=finding_id)
        elif action == "reencode":
            from services.subtitle_health.fixers import reencode

            res = reencode.apply_to_sidecar(path, finding_id=finding_id)
        elif action == "shift_timing":
            from providers.download_manager import _video_for_sidecar
            from services.subtitle_health.fixers import shift_timing

            video = _video_for_sidecar(path)
            if not video:
                return {"changed": False, "reason": "video not found"}
            res = shift_timing.apply_to_sidecar(path, video, finding_id=finding_id)
        elif action == "quarantine_wrong_sidecar":
            from providers.download_manager import _video_for_sidecar
            from services.subtitle_health.checkers.timing_alignment import still_mismatched
            from services.suspect_sidecars import quarantine_wrong_sidecar

            video = _video_for_sidecar(path)
            if not video or not still_mismatched(finding, video):
                return {"changed": False, "reason": "timing mismatch no longer confirmed"}
            reason = "; ".join(finding.get("snippets") or []) or "timing does not fit the video"
            res = {"changed": quarantine_wrong_sidecar(path, video, reason)}
            if not res["changed"]:
                res["reason"] = "not an automatic download; left in place"
        elif action == "trash_sidecar":
            from services.subtitle_health.fixers import trash_sidecar

            res = trash_sidecar.apply(path, finding_id=finding_id)
        elif action == "quarantine_sidecar":
            from services.subtitle_health.fixers import quarantine_sidecar

            res = quarantine_sidecar.apply(path, finding_id=finding_id)
        elif action == "extract_clean_sidecar":
            from services.subtitle_health.fixers import extract_clean_sidecar

            res = extract_clean_sidecar.apply(
                path,
                sub_index=sub_index,
                codec=opts.get("codec", "subrip"),
                lang=lang,
                finding_id=finding_id,
            )
        elif action == "remux_track":
            from services.subtitle_health.fixers import remux_track

            res = remux_track.apply(
                path,
                sub_index=sub_index,
                codec=opts.get("codec", "subrip"),
                lang=lang,
                finding_id=finding_id,
            )
        elif action == "metadata_correction":
            from subtitle_tags import valid_tag

            new_lang = opts.get("new_lang") or ""
            if not valid_tag(new_lang):
                return {"changed": False, "reason": "valid new_lang required"}
            from services.subtitle_health.fixers import metadata_correction

            if kind == "embedded":
                res = metadata_correction.apply_embedded_lang(
                    path, sub_index=sub_index, new_lang=new_lang, finding_id=finding_id
                )
            else:
                res = metadata_correction.apply_sidecar_rename(
                    path, new_lang=new_lang, finding_id=finding_id
                )
        else:
            return {"changed": False, "reason": f"unknown action: {action}"}
    except Exception as exc:
        logger.exception("subtitle_health: fix %s failed for finding %s", action, finding_id)
        return {"changed": False, "reason": f"fix failed: {exc}"}

    if res.get("changed"):
        store.mark_finding(
            finding_id,
            "mitigated" if res.get("status") == "mitigated_by_sidecar" else "resolved",
        )
        if kind == "sidecar":
            _refresh_other_findings(finding, res.get("fix_id"))
    return res
