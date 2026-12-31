"""Find and remove sign cues from the full SRT sidecars of the library (Leadale, 2026-12-06).

``services.srt_sign_cues`` decides per file which cues are signs. This module walks the
library (a background job, see ``audit_jobs``), lists the files with findings and cleans the
ones the user picks. Cleaning rewrites the sidecar without those cues and nothing else:

* the cues to remove are named by the caller (nothing is chosen for it) and the sidecar must
  still be the file the scan read (its SHA-256),
* the signs are found again from the file as it is now; a position only selects among them,
* the original is saved as the single-slot ``.sublarr/backups`` copy the subtitle processor
  uses, or, when that slot is taken, as a uniquely named dated copy next to it; the copy is
  compared with the original before anything is written,
* the result is checked: it holds exactly the cues of the original minus the removed ones.
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime

from services.srt_sign_cues import SignCue, find_sign_cues, parse_srt, remove_cues

logger = logging.getLogger(__name__)

#: Plain full sidecars only; ``.forced`` or ``.signs`` files hold signs on purpose.
_FORMATS = ("srt",)
#: Findings kept in a stored result; the count says how many there were.
MAX_FINDINGS = 2000


@dataclass
class SignFinding:
    video: str
    sidecar: str
    language: str
    cues: int
    signs: list[SignCue]
    sha256: str

    @property
    def confirmed(self) -> int:
        return sum(1 for s in self.signs if s.confirmed)

    @property
    def strong(self) -> int:
        return sum(1 for s in self.signs if s.confidence == "strong")

    def as_dict(self) -> dict:
        return {
            "video": self.video,
            "sidecar": self.sidecar,
            "language": self.language,
            "cues": self.cues,
            "strong": self.strong,
            "confirmed": self.confirmed,
            "possible": len(self.signs) - self.strong,
            "sha256": self.sha256,
            "signs": [s.as_dict() for s in self.signs],
        }


@dataclass
class SignScan:
    videos: int = 0
    files: int = 0
    findings: list[SignFinding] = field(default_factory=list)
    cancelled: bool = False

    def as_dict(self) -> dict:
        findings = sorted(self.findings, key=lambda f: (-f.strong, f.sidecar))
        return {
            "videos": self.videos,
            "files": self.files,
            "count": len(findings),
            "strong": sum(f.strong for f in findings),
            "confirmed": sum(f.confirmed for f in findings),
            "possible": sum(len(f.signs) - f.strong for f in findings),
            "cancelled": self.cancelled,
            "truncated": len(findings) > MAX_FINDINGS,
            "findings": [f.as_dict() for f in findings[:MAX_FINDINGS]],
        }


def _read(path: str) -> tuple[str, str] | None:
    """``(text, sha256 of the bytes)`` of a UTF-8 file, or None."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()
    except (OSError, UnicodeDecodeError):
        return None


def keep_texts() -> frozenset[str]:
    """The cue texts the user never wants taken for signs (``sign_cue_keep_texts``)."""
    from config import get_settings

    raw = getattr(get_settings(), "sign_cue_keep_texts", "") or ""
    return frozenset(line.strip().casefold() for line in str(raw).splitlines() if line.strip())


def _sidecars(video: str):
    """``(path, language)`` of the plain full SRT sidecars next to ``video``."""
    from config_language_data import normalize_language_code
    from services.sidecar_scan import scan_subtitle_sidecars

    for sidecar in scan_subtitle_sidecars(video):
        fmt = str(sidecar.get("format") or "").lower()
        if sidecar.get("modifier") or sidecar.get("combined") or fmt not in _FORMATS:
            continue
        if not sidecar.get("language"):
            continue
        yield sidecar["path"], normalize_language_code(sidecar["language"])


def _signs_of(video: str | None, cues, budget: list[int] | None = None) -> list[SignCue]:
    """The sign candidates of ``cues``; when the video has an ASS that fits, it judges them."""
    signs = find_sign_cues(cues, keep_texts())
    if not signs or not video:
        return signs
    try:
        from services.ass_sign_witness import witness_for

        witness = witness_for(video, budget)
        if witness is not None and witness.fit(cues):
            return find_sign_cues(cues, keep_texts(), witness)
    except Exception as exc:  # noqa: BLE001 — without the ASS the candidates stand as they are
        logger.debug("sign-cue audit: no ASS witness for %s: %s", video, exc)
    return signs


def finding_for(
    video: str, path: str, language: str, budget: list[int] | None = None
) -> SignFinding | None:
    read = _read(path)
    if read is None:
        return None
    text, digest = read
    cues = parse_srt(text)
    signs = _signs_of(video, cues, budget)
    if not signs:
        return None
    return SignFinding(
        video=video,
        sidecar=path,
        language=language,
        cues=len(cues),
        signs=signs,
        sha256=digest,
    )


def scan_sign_cues(
    language: str | None = None,
    path: str | None = None,
    progress=None,
    should_stop=None,
) -> SignScan:
    """Every sidecar of the library with sign cues. Reads only."""
    from services.ass_sign_witness import EXTRACT_BUDGET
    from services.library_videos import iter_library_videos

    budget = [EXTRACT_BUDGET]
    scan = SignScan()
    videos = [v.path for v in iter_library_videos(path=path)]
    scan.videos = len(videos)
    for done, video in enumerate(videos, 1):
        if should_stop is not None and should_stop():
            scan.cancelled = True
            break
        try:
            for sidecar, lang in _sidecars(video):
                if language and lang != language:
                    continue
                scan.files += 1
                finding = finding_for(video, sidecar, lang, budget)
                if finding is not None:
                    scan.findings.append(finding)
        except Exception as exc:  # noqa: BLE001 — one odd file must not stop the audit
            logger.warning("sign-cue audit: skipped %s: %s", video, exc)
        if progress is not None:
            progress(done, len(videos))
    return scan


def _video_of(sidecar: str) -> str | None:
    try:
        from providers.download_manager import _video_for_sidecar

        return _video_for_sidecar(sidecar)
    except Exception as exc:  # noqa: BLE001 — no video, no ASS witness
        logger.debug("sign-cue audit: no video for %s: %s", sidecar, exc)
        return None


def _backup(path: str) -> str | None:
    """Keep the original: the single-slot ``.bak``, or a uniquely named dated copy when that
    is taken. Returns the backup's path once it is verified equal to the original."""
    import uuid

    from subtitle_filename import bak_dir_for, bak_path_for, find_existing_bak
    from utils.atomic_write import atomic_copyfile
    from utils.file_revision import file_sha256

    try:
        if find_existing_bak(path) is None:
            target = bak_path_for(path)
        else:
            stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
            base, ext = os.path.splitext(os.path.basename(path))
            target = os.path.join(
                bak_dir_for(path), f"{base}.signs{stamp}-{uuid.uuid4().hex[:8]}.bak{ext}"
            )
        os.makedirs(os.path.dirname(target), exist_ok=True)
        atomic_copyfile(path, target, replace=False, source_sha256=file_sha256(path))
        return target
    except OSError as exc:
        logger.warning("sign-cue clean: no backup of %s: %s", path, exc)
        return None


def clean_sidecar(path: str, positions: set[int], sha256: str) -> str:
    """Remove the sign cues at ``positions`` from one SRT; returns the outcome.

    ``cleaned``, ``changed`` (not the file the scan read), ``nothing`` (none of the positions
    is a sign now), ``unsafe``, ``unreadable``, ``no_backup`` or ``failed``. Only cues that
    are found as signs in the file as it is now can be removed.
    """
    from config import get_settings
    from security_utils import is_safe_path
    from utils.atomic_write import atomic_write_bytes

    media_path = getattr(get_settings(), "media_path", "/media")
    if not is_safe_path(path, media_path) or os.path.splitext(path)[1].lower() != ".srt":
        return "unsafe"
    read = _read(path)
    if read is None:
        return "unreadable"
    text, digest = read
    if digest != sha256:
        return "changed"
    cues = parse_srt(text)
    signs = {s.position: s for s in _signs_of(_video_of(path), cues)}
    take = {p for p in positions if p in signs}
    if not take:
        return "nothing"
    cleaned = remove_cues(text, take)
    after = parse_srt(cleaned)
    expected = [(c.start_ms, c.end_ms, c.text) for c in cues if c.position not in take]
    if [(c.start_ms, c.end_ms, c.text) for c in after] != expected:
        logger.error("sign-cue clean: result of %s differs from the plan, not written", path)
        return "failed"
    backup = _backup(path)
    if backup is None:
        return "no_backup"
    try:
        atomic_write_bytes(path, cleaned.encode("utf-8"), expected_sha256=digest)
    except OSError as exc:
        logger.warning("sign-cue clean: could not write %s: %s", path, exc)
        return "failed"
    removed = "; ".join(f"{signs[p].start_ms}ms {signs[p].text!r}" for p in sorted(take))
    logger.info(
        "sign-cue clean: %s: %d cue(s) removed (%s), sha256 %s -> %s, backup %s",
        path,
        len(take),
        removed[:600],
        digest[:12],
        hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:12],
        backup,
    )
    from services.action_log_undo import record_sidecar_change

    record_sidecar_change(
        "signs_cleaned",
        path,
        backup,
        summary_key="sign_cues_removed",
        params={"count": len(take)},
    )
    return "cleaned"


def clean_sidecars(items: list[dict]) -> dict:
    """Clean each ``{path, positions, sha256}``; counts per outcome."""
    counts: dict[str, int] = {}
    cleaned_paths: list[str] = []
    for item in items:
        outcome = clean_sidecar(item["path"], set(item["positions"]), item["sha256"])
        counts[outcome] = counts.get(outcome, 0) + 1
        if outcome == "cleaned":
            cleaned_paths.append(item["path"])
    _notify(cleaned_paths)
    return counts


#: Files one automatic pass may rewrite: a brake in case the detector goes wrong.
AUTO_MAX_FILES = 500


def auto_clean(scan: SignScan) -> dict:
    """Remove the candidates the fansub's own ASS confirms as signs, without asking (opt-in).

    Heuristics alone do not delete anything unattended: a review of a real library found
    lyrics and calls among the ``strong`` candidates. Returns the count per outcome plus ``cues``, the number of cues taken. Each file still
    goes through ``clean_sidecar``: same hash check, same backup, same verification. Findings
    of cleaned files are replaced by what the file holds now.
    """
    counts: dict[str, int] = {}
    cues = 0
    kept: list[SignFinding] = []
    for finding in scan.findings:
        take = [s.position for s in finding.signs if s.confirmed]
        if not take or counts.get("cleaned", 0) >= AUTO_MAX_FILES:
            kept.append(finding)
            continue
        outcome = clean_sidecar(finding.sidecar, set(take), finding.sha256)
        counts[outcome] = counts.get(outcome, 0) + 1
        if outcome != "cleaned":
            kept.append(finding)
            continue
        cues += len(take)
        _notify([finding.sidecar])
        again = finding_for(finding.video, finding.sidecar, finding.language)
        if again is not None:
            kept.append(again)
    scan.findings = kept
    counts["cues"] = cues
    logger.info("sign-cue auto clean: %s", counts)
    return counts


def _notify(sidecars: list[str]) -> None:
    """Tell the media servers the subtitle changed (best effort)."""
    if not sidecars:
        return
    try:
        from providers.download_manager import _video_for_sidecar
        from services.media_server_notify import notify_media_servers_batch

        videos = [v for v in (_video_for_sidecar(s) for s in sidecars) if v]
        notify_media_servers_batch(videos)
    except Exception as exc:  # noqa: BLE001 — a refresh is best effort
        logger.debug("sign-cue clean: media server not told: %s", exc)
