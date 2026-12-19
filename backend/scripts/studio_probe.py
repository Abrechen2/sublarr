"""Generate a synthetic VFR scene. Run from backend with python -m scripts.studio_probe."""

import argparse
import json
import subprocess
import time
from pathlib import Path

from services.studio_preview import reference_clip, transcribe_selection

ASS = r"""[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,30,&H0000FFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,15,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\an7\pos(40,40)}Über den Wolken
Dialogue: 1,0:00:02.00,0:00:04.00,Default,,0,0,0,,Der letzte Zug
"""


def fixture(directory: Path, font: Path, speech: Path | None) -> Path:
    directory.mkdir()
    video = directory / "scene.mkv"
    captions = directory / "input.ass"
    captions.write_text(ASS, encoding="utf-8")
    audio = ["-i", str(speech)] if speech else ["-f", "lavfi", "-i", "sine=frequency=880:d=5"]
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=640x360:r=24:d=5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:d=5",
            *audio,
            "-i",
            str(captions),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-map",
            "3:s",
            "-vf",
            r"select=lt(t\,2)+not(mod(n\,2))",
            "-fps_mode",
            "vfr",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            "-c:s",
            "ass",
            "-attach",
            str(font),
            "-metadata:s:t:0",
            "mimetype=application/x-truetype-font",
            "-metadata:s:t:0",
            "filename=DejaVuSans.ttf",
            str(video),
        ],
        check=True,
        timeout=30,
    )
    return video


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for synthetic test media")
    parser.add_argument("--font", type=Path, required=True, help="Local DejaVu Sans TTF")
    parser.add_argument("--speech", type=Path, help="Optional five-second test WAV for track 2")
    parser.add_argument("--model", type=Path, help="Optional local faster-whisper model directory")
    parser.add_argument("--language", default="en")
    args = parser.parse_args()
    if args.model and (not args.speech or not args.model.is_dir()):
        parser.error("Provide a speech sample and a local model directory")
    video = fixture(args.output, args.font, args.speech)
    report = {}
    for index in (0, 1):
        start = time.perf_counter()
        data = reference_clip(video, audio_index=index, ass_index=0, duration_ms=5000)
        report[f"preview_{index}_ms"] = round((time.perf_counter() - start) * 1000)
        (args.output / f"preview-{index}.webm").write_bytes(data)
    if args.model:
        from whisper.faster_whisper_backend import FasterWhisperBackend

        backend = FasterWhisperBackend(
            model_size=str(args.model.resolve()),
            device="cpu",
            compute_type="int8",
            cpu_threads=2,
            model_path=str(args.model.resolve()),
        )
        original = set(args.output.iterdir())
        start = time.perf_counter()
        draft = transcribe_selection(
            video, audio_index=1, start_ms=0, end_ms=5000, backend=backend, language=args.language
        )
        if (
            not draft.success
            or not draft.srt_content.strip()
            or original != set(args.output.iterdir())
        ):
            raise RuntimeError("Missing draft or unexpected sidecar")
        report.update(
            whisper_ms=round((time.perf_counter() - start) * 1000), segments=draft.segment_count
        )
    print(json.dumps(report))


if __name__ == "__main__":
    main()
