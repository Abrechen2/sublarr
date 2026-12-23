"""Bounded reference frames and sign tools. All generated files are short-lived."""

import re
from functools import lru_cache
from pathlib import Path
from subprocess import SubprocessError, run
from tempfile import TemporaryDirectory


def frame(media: Path, ms: int, ass: str = "") -> bytes:
    with TemporaryDirectory(prefix="studio-frame-") as directory:
        filters = ["scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2"]
        if ass:
            if len(ass) > 250000 or re.search(r"(?im)^\s*\[(?:fonts|graphics)\]", ass):
                raise ValueError("Invalid script")
            Path(directory, "frame.ass").write_text(ass, encoding="utf-8")
            filters.extend([f"setpts=PTS-STARTPTS+{ms}/1000/TB", "ass=frame.ass"])
        data = run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-threads",
                "2",
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi",
                "-ss",
                f"{ms / 1000:.3f}",
                "-i",
                str(media),
                "-map",
                "0:V:0",
                "-frames:v",
                "1",
                "-vf",
                ",".join(filters),
                "-threads",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ],
            cwd=directory,
            capture_output=True,
            check=True,
            timeout=18,
        ).stdout
        if not data:
            raise RuntimeError("No frame")
        return data


def region(image, box):
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(type(v) is not int or not 0 <= v <= 100 for v in box)
    ):
        raise ValueError("Invalid crop")
    x, y, w, h = box
    if w < 2 or h < 2 or x + w > 100 or y + h > 100:
        raise ValueError("Invalid crop")
    return (
        image.width * x // 100,
        image.height * y // 100,
        image.width * (x + w) // 100,
        image.height * (y + h) // 100,
    )


def sign(media: Path, ms: int, box, language: str, end: int | None):
    from io import BytesIO

    from PIL import Image, ImageOps

    image = Image.open(BytesIO(frame(media, ms))).convert("L")
    bounds = region(image, box)
    crop = image.crop(bounds)
    if end is not None:
        if type(end) is not int or not 0 < end - ms <= 30000 or max(box[2:]) > 60:
            raise ValueError("Invalid window")
        import cv2
        import numpy as np

        other = np.asarray(Image.open(BytesIO(frame(media, end))).convert("L"))
        pattern = np.asarray(crop)
        if float(pattern.std()) < 6:
            raise ValueError("Flat region")
        result = cv2.matchTemplate(other, pattern, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < 0.7:
            raise ValueError("Ambiguous match")
        return dict(
            dx=(x - bounds[0]) / image.width,
            dy=(y - bounds[1]) / image.height,
            score=round(score, 3),
        )
    if language not in ocr_languages():
        raise ValueError("Unsupported OCR language")
    buf = BytesIO()
    sample = ImageOps.autocontrast(crop)
    # Enlarging already large characters can split one Japanese line into two.
    if crop.height < 80:
        sample = sample.resize((crop.width * 2, crop.height * 2))
    sample.save(buf, "PNG")
    text = (
        run(
            ["tesseract", "stdin", "stdout", "-l", language, "--psm", "6"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=15,
            check=True,
        )
        .stdout.decode("utf-8")
        .strip()
    )
    return dict(text=text[:2000])


def font_coverage(family, text):
    """Report the resolved server font and missing codepoints before fallback."""
    if (
        not isinstance(family, str)
        or not re.fullmatch(r"[\w .-]{1,120}", family)
        or not family.strip()
        or not isinstance(text, str)
        or len(text) > 5000
    ):
        raise ValueError("Invalid font or sample")
    result = run(
        ["fc-match", "-f", "%{family}\\n%{charset}", "--", family],
        capture_output=True,
        check=True,
        timeout=5,
    ).stdout.decode()
    name, ranges = result.split("\n", 1)
    covered = []
    for item in ranges.split():
        span = item.split("-")
        covered.append((int(span[0], 16), int(span[-1], 16)))
    missing = [
        c
        for c in dict.fromkeys(text)
        if not c.isspace() and not any(a <= ord(c) <= b for a, b in covered)
    ]
    return {"family": name, "missing": "".join(missing)}


@lru_cache(maxsize=1)
def ocr_languages():
    """Only enable language packs locally available to Tesseract."""
    try:
        lines = (
            run(["tesseract", "--list-langs"], capture_output=True, check=True, timeout=5)
            .stdout.decode()
            .splitlines()
        )
    except (OSError, SubprocessError):
        return []
    return sorted(
        {v for v in lines if re.fullmatch(r"[a-z]{3}(?:_[a-z]+)?", v) and v not in {"osd", "equ"}}
    )
