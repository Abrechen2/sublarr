"""Subtitle samples shared by the sidecar regression tests."""


def _stamp(second: int) -> str:
    return f"{second // 60:02}:{second % 60:02}"


def srt(count: int, word: str = "Welt") -> str:
    return "".join(
        f"{i}\n00:{_stamp(i)},000 --> 00:{_stamp(i)},900\nHallo {word} {i}\n\n"
        for i in range(1, count + 1)
    )


def ass(count: int) -> str:
    events = "".join(
        f"Dialogue: 0,0:{_stamp(i)}.00,0:{_stamp(i)}.90,Default,,0,0,0,,Hallo Welt {i}\n"
        for i in range(1, count + 1)
    )
    return (
        "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
        "Style: Default,Arial,20\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + events
    )


def save_download(path, body: str) -> str:
    from providers.base import SubtitleFormat, SubtitleResult
    from providers.download_manager import save_subtitle

    result = SubtitleResult(
        provider_name="os",
        subtitle_id="9",
        language="de",
        format=SubtitleFormat.SRT,
        filename="x.srt",
    )
    result.content = body.encode()
    return save_subtitle(result, str(path))
