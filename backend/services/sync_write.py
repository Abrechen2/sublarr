"""One guarded publication step for manual and background synchronization."""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from threading import Lock

from utils.atomic_write import atomic_write_bytes

_publication = Lock()


MAX_BYTES = 8 * 1024**2


def read_source(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise RuntimeError("Unsafe or oversized sync file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if not raw.strip() or len(raw) > MAX_BYTES:
        raise RuntimeError("Empty or oversized sync file")
    return raw


def _layout(data: bytes, fmt: str) -> bytes:
    """Compare every non-timing field, including ASS headers, tags and comments."""
    import re

    from services.reference_sync import ASS, SRT, _ms

    ass = fmt in {".ass", ".ssa"}
    pattern = ASS if ass else SRT
    if fmt == ".vtt":
        pattern = re.compile(
            rb"(?m)^(\d{2}:\d{2}:\d{2}\.\d{3})([ \t]+-->[ \t]+)(\d{2}:\d{2}:\d{2}\.\d{3})"
        )
    data = data.replace(b"\r\n", b"\n").rstrip(b"\n")
    expected = len(re.findall(rb"(?im)^(?:Dialogue|Comment):", data)) if ass else data.count(b"-->")

    def strip_time(match):
        first, last = match[2 if ass else 1], match[3]
        if not ass:
            first, last = first.replace(b".", b","), last.replace(b".", b",")
        if _ms(first) >= _ms(last) or any(
            int(part) >= 60 for t in (first, last) for part in re.split(rb"[:,.]", t)[1:3]
        ):
            raise RuntimeError("Invalid sync timing")
        return match[1] if ass else match[2]

    result, count = pattern.subn(strip_time, data)
    if not count or count != expected:
        raise RuntimeError("Incomplete sync timestamps")
    return result


def validated_output(subtitle_path: str, output_path: str, original: bytes) -> bytes:
    fmt = Path(subtitle_path).suffix.lower()
    output = read_source(Path(output_path))
    if _layout(original, fmt) != _layout(output, fmt):
        raise RuntimeError("Sync changed subtitle content or formatting")
    return output


class StalePreviewError(RuntimeError):
    """The recomputed result is not the one the user approved."""


def preview_key(original: bytes, output: bytes) -> str:
    """Bind the complete input and candidate without retaining either server-side."""
    digest = sha256(len(original).to_bytes(8, "big"))
    digest.update(original)
    digest.update(output)
    return digest.hexdigest()


def commit_sync(
    subtitle_path: str,
    output_path: str,
    original: bytes,
    *,
    preview_id: str | None = None,
    guard: Callable[[], None] | None = None,
) -> str | None:
    """Return the verified pre-change backup, or None for a no-op."""
    output = validated_output(subtitle_path, output_path, original)
    if preview_id is not None and preview_key(original, output) != preview_id:
        raise StalePreviewError("Subtitle or result changed since preview")
    return publish(subtitle_path, original, output, guard=guard)


def publish(
    subtitle_path: str, original: bytes, output: bytes, *, guard: Callable[[], None] | None = None
) -> str | None:
    """Return the exact undo point chosen under the shared lock, or None for no change."""
    from services.subtitle_versions import backup_before_change

    source = Path(subtitle_path)
    with _publication:
        if guard:
            guard()
        if read_source(source) != original:
            raise StalePreviewError("Subtitle changed during sync")
        if output == original:
            return None
        backup = backup_before_change(subtitle_path)
        if not backup or read_source(Path(backup)) != original:
            raise RuntimeError("Could not verify sync backup")
        if guard:
            guard()
        if read_source(source) != original:
            raise RuntimeError("Subtitle changed during backup")
        atomic_write_bytes(subtitle_path, output, expected_sha256=sha256(original).hexdigest())
        return backup
