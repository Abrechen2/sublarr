"""Choose the output only after translating in the source format."""

import os

from pysubs2 import Color, SSAStyle


def write_translation(subs, path, source_format, settings):
    from translator._helpers import save_translated_output

    requested = getattr(settings, "translation_output_format", "auto")
    fmt = requested if requested in ("ass", "srt") else source_format
    if fmt != source_format:
        path = f"{os.path.splitext(path)[0]}.{fmt}"

    if fmt == "ass" and (source_format != "ass" or not settings.translation_ass_keep_styles):
        color = bytes.fromhex(settings.translation_ass_color[1:])
        style = SSAStyle(
            fontname=settings.translation_ass_font.strip(),
            fontsize=settings.translation_ass_size,
            primarycolor=Color(*color),
            outlinecolor=Color(*bytes.fromhex(settings.translation_ass_outline_color[1:])),
            backcolor=Color(*bytes.fromhex(settings.translation_ass_shadow_color[1:])),
            marginv=settings.translation_ass_margin,
            outline=settings.translation_ass_outline,
            shadow=settings.translation_ass_shadow,
        )
        if source_format == "ass":
            # Keep style names, alignment, and inline positioning intact.
            for existing in subs.styles.values():
                for field in (
                    "fontname",
                    "fontsize",
                    "primarycolor",
                    "outlinecolor",
                    "backcolor",
                    "marginv",
                    "outline",
                    "shadow",
                ):
                    setattr(existing, field, getattr(style, field))
        else:
            subs.styles["Default"] = style

    save_translated_output(subs, path, fmt)
    return path, fmt
