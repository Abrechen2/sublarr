"""Fix wrong language labels: mkvpropedit (embedded) or rename (sidecar)."""

from __future__ import annotations

import os
import subprocess
from hashlib import sha256

from subtitle_tags import valid_tag

_LANG3 = {"de": "ger", "en": "eng"}


def _run_mkvpropedit(video_path: str, track_selector: str, lang3: str) -> bool:
    from remux import _safe_arg_path

    cmd = [
        "mkvpropedit",
        _safe_arg_path(video_path),
        "--edit",
        track_selector,
        "--set",
        f"language={lang3}",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return result.returncode == 0


def apply_embedded_lang(video_path: str, *, sub_index: int, new_lang: str, finding_id=None) -> dict:
    if not valid_tag(new_lang):
        return {"changed": False, "reason": "invalid new_lang"}

    from services.subtitle_health import store

    lang3 = _LANG3.get(new_lang, new_lang)
    # mkvpropedit selector is 1-based per track-type; map the subtitle sub_index.
    selector = f"track:s{sub_index + 1}"
    ok = _run_mkvpropedit(video_path, selector, lang3)
    if not ok:
        return {"changed": False, "reason": "mkvpropedit failed"}
    fix_id = store.record_fix(
        finding_id=finding_id,
        fixer="metadata_correction",
        action="metadata_correction",
        target_path=video_path,
        trashed_original_path=None,
        original_hash="",
        fixed_hash="",
        reversible=False,
    )
    return {"changed": True, "fix_id": fix_id}


def apply_sidecar_rename(path: str, *, new_lang: str, finding_id=None) -> dict:
    if not valid_tag(new_lang):
        return {"changed": False, "reason": "invalid new_lang"}

    from services.subtitle_health import store

    d = os.path.dirname(path)
    name = os.path.basename(path)
    stem, ext = os.path.splitext(name)
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(name)
    if not parsed or parsed.is_backup:
        return {"changed": False, "reason": "ambiguous subtitle filename"}
    suffix = stem[len(parsed.base) + 1 :].split(".")[1:]
    new_name = ".".join([parsed.base, new_lang, *suffix]) + ext
    new_path = os.path.join(d, new_name)
    if os.path.lexists(new_path):
        return {"changed": False, "reason": "target name already exists"}
    if os.path.commonpath([os.path.realpath(new_path), os.path.realpath(d)]) != os.path.realpath(d):
        return {"changed": False, "reason": "unsafe target path"}
    from services.subtitle_health.fixers.common import read_revision
    from services.subtitle_health.raw_io import md5_bytes
    from utils.atomic_write import move_no_replace

    if slot_taken(new_path, besides=path):
        return {"changed": False, "reason": "target language already exists"}
    revision = read_revision(path)
    if revision is None:
        return {"changed": False, "reason": "unsafe or unsupported subtitle"}
    # Recorded first: a renamed file nobody noted could not be renamed back.
    fix_id = store.record_fix(
        finding_id=finding_id,
        fixer="metadata_correction",
        action="metadata_correction",
        target_path=path,
        trashed_original_path=new_path,
        original_hash=md5_bytes(revision.data),
        fixed_hash="",
        reversible=True,
    )
    if fix_id is None:
        return {"changed": False, "reason": "undo could not be recorded"}
    try:
        move_no_replace(path, new_path, expected_sha256=sha256(revision.data).hexdigest())
    except OSError as exc:
        store.withdraw_fix(fix_id)
        if isinstance(exc, FileExistsError):
            return {"changed": False, "reason": "target name already exists"}
        raise
    return {"changed": True, "fix_id": fix_id, "new_path": new_path}


def slot_taken(path: str, *, besides: str) -> bool:
    """Whether another subtitle of the language and kind of ``path`` is active beside it.

    Any format counts: a second main track of a language leaves the player to guess.
    """
    from services.sidecar_lookup import matching_sidecars
    from subtitle_filename import parse_subtitle_filename

    parsed = parse_subtitle_filename(path)
    if not parsed:
        return False
    video = os.path.join(os.path.dirname(path), parsed.base + ".mkv")
    return any(
        sibling != besides and other.modifiers == parsed.modifiers
        for sibling, other in matching_sidecars(video, parsed.language, occupancy=True)
    )
