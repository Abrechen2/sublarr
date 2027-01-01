"""Write only Studio sidecars beside a resolved video. Never accept a destination path."""

import errno
import hashlib
import json
import re
import secrets
import tempfile
from pathlib import Path
from threading import Lock

import pysubs2

from subtitle_tags import valid_tag
from utils.atomic_write import atomic_write_bytes, move_no_replace, remove_exact
from utils.file_revision import file_sha256, video_revision

_guard = Lock()
_MAX_EXPORT_BYTES = 5_000_000


class ChangedError(Exception):
    pass


def target_for(media, language, role, fmt):
    if (
        not valid_tag(language)
        or role not in ("dialog", "sign", "forced", "sdh", "song")
        or fmt not in ("srt", "ass")
    ):
        raise ValueError("Invalid track")
    suffix = "" if role == "dialog" else "." + role
    return media.with_name(f"{media.stem}.studio.{language}{suffix}.{fmt}")


def _revision(file, *, sidecar=False):
    if file.is_symlink():
        raise ChangedError
    if not file.exists():
        return None
    if not file.is_file():
        raise ChangedError
    stat = file.stat()
    try:
        if not sidecar:
            # Keep the legacy prefix for receipts already issued. Bounded
            # reads are enough to notice a changed container without scanning GBs.
            device, inode, size, mtime, sample, ctime = video_revision(str(file))
            return f"{inode}-{size}-{mtime}:{device}-{ctime}-{sample}"
        if stat.st_size > _MAX_EXPORT_BYTES:
            raise ChangedError
        return f"{stat.st_ino}-{stat.st_size}-{stat.st_mtime_ns}:{file_sha256(str(file))}"
    except OSError as exc:
        raise ChangedError from exc


def _fingerprint(media, target):
    return [_revision(media), _revision(target, sidecar=True)]


def _write(target, content, check, before):
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".studio-", delete=False) as out:
        tmp = Path(out.name)
    try:
        tmp.write_bytes(content)
        if tmp.read_bytes() != content:
            raise OSError("Write verification failed")
        tmp.chmod(0o644)
        check()
        if before is None:
            move_no_replace(str(tmp), str(target))
        else:
            atomic_write_bytes(str(target), content, expected_sha256=before)
    except OSError as exc:
        if exc.errno == errno.EBUSY:
            raise ChangedError from exc
        raise
    finally:
        tmp.unlink(missing_ok=True)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def export(media, config, body):
    if has_studio_video(media):
        raise ChangedError
    target = target_for(media, body.get("lang"), body.get("role"), body.get("format"))
    operation = body.get("operation")
    root = Path(config) / "studio-exports"

    def unchanged(expected):
        if _fingerprint(media, target) != expected:
            raise ChangedError

    with _guard:
        version = _fingerprint(media, target)
        current_digest = version[1].partition(":")[2] if version[1] else None
        if operation == "inspect":
            return {"name": target.name, "version": version, "exists": version[1] is not None}
        if operation == "undo":
            token = body.get("receipt")
            if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{48}", token):
                raise ValueError("Invalid receipt")
            receipt = root / (token + ".json")
            if not receipt.is_file():
                raise ChangedError
            info = json.loads(receipt.read_text())
            if (
                info["target"] != str(target)
                or not version[0]
                or info["media"] not in (version[0], version[0].partition(":")[0])
                or version[1] is None
                or current_digest != info["after"]
            ):
                raise ChangedError
            if info["before"] is None:
                unchanged(version)
                remove_exact(str(target), info["after"])
            else:
                backup = (root / (token + ".bak")).read_bytes()
                if _digest(backup) != info["before"]:
                    raise ChangedError
                _write(target, backup, lambda: unchanged(version), current_digest)
            receipt.unlink()
            return {"name": target.name, "restored": True}
        if operation != "save":
            raise ValueError("Unknown operation")
        unchanged(body.get("version"))
        exists = version[1] is not None
        if exists and body.get("replace") is not True:
            raise ChangedError
        text = body.get("content")
        if (
            not isinstance(text, str)
            or not text
            or len(text.encode()) > _MAX_EXPORT_BYTES
            or "\x00" in text
        ):
            raise ValueError("Invalid content")
        parsed = pysubs2.SSAFile.from_string(text, format_=body["format"])
        if not parsed.events or any(e.end <= e.start for e in parsed if not e.is_comment):
            raise ValueError("Invalid subtitle")
        data = text.encode()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        token = secrets.token_hex(24)
        before = None
        if exists:
            old = target.read_bytes()
            before = _digest(old)
            if before != current_digest:
                raise ChangedError
            backup = root / (token + ".bak")
            backup.write_bytes(old)
            if backup.read_bytes() != old:
                raise OSError("Backup verification failed")
        receipt = root / (token + ".json")
        receipt.write_text(
            json.dumps(
                dict(target=str(target), media=version[0], before=before, after=_digest(data))
            )
        )
        _write(target, data, lambda: unchanged(version), before)
        return {"name": target.name, "receipt": token}


def has_studio_video(media):
    # A real Film.studio.mkv owns Film.studio.en.ass. Do not mix the two.
    stem = media.stem.casefold() + ".studio"
    return any(
        p.stem.casefold() == stem
        and p.suffix.lower() in {".mkv", ".mp4", ".m4v", ".webm", ".avi", ".mov"}
        for p in media.parent.iterdir()
    )


def list_exports(media):
    from services.sidecar_scan import scan_subtitle_sidecars

    if has_studio_video(media):
        return []
    matches = []
    for entry in scan_subtitle_sidecars(str(media.with_name(media.stem + ".studio.mkv"))):
        path = Path(entry["path"])
        if entry.get("combined") or path.is_symlink() or not path.is_file():
            continue
        if entry["format"] not in ("ass", "srt") or entry.get("modifier") not in (
            None,
            "forced",
            "sdh",
            "song",
            "sign",
        ):
            continue
        matches.append(entry)
    return matches


def wanted_export(video_path, language, subtitle_type):
    """Recognise only complete, unambiguous Studio exports without granting cleanup rights."""
    from providers.format_validator import _validate_subtitle_content, detect_format_from_content
    from services.foreign_tracks.sidecars import _usable
    from services.sidecar_lookup import matching_sidecars

    if not valid_tag(language) or subtitle_type not in {"full", "forced"}:
        return None
    media = Path(video_path)
    candidates = matching_sidecars(str(media.with_name(media.stem + ".studio.mkv")), language)
    if not candidates or has_studio_video(media):
        return None
    modifiers = ("forced",) if subtitle_type == "forced" else ()
    for fmt in ("ass", "srt"):
        for path, parsed in candidates:
            if parsed.extension != fmt or parsed.modifiers != modifiers:
                continue
            if subtitle_type == "full":
                if _usable(path, fmt):
                    return fmt
                continue
            data = Path(path).read_bytes()
            if (
                _validate_subtitle_content(data, fmt)[0]
                and detect_format_from_content(data).value == fmt
            ):
                return fmt
    return None
