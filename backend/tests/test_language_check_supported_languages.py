"""The language check only knows German and English and judges nothing else.

VM test of 2.1.1-rc.3: correct pt-BR, es-419 and Italian subtitles were
"confirmed" English with 1.00, and a German ASS too, because of its headers.
"""

import pytest

from services.subtitle_health.checkers import container_metadata_drift, language_mislabel
from services.subtitle_health.models import TargetKind
from services.subtitle_health.scan import ScanContext, Target

PORTUGUESE = "Amanhã vamos viajar com toda a família para as montanhas e estamos muito felizes."
SPANISH = "Mañana viajamos con toda la familia a las montañas y estamos muy contentos por eso."
ITALIAN = "Domani andiamo con tutta la famiglia in montagna e siamo molto felici della vacanza."
GERMAN = (
    "Wir fahren morgen mit der ganzen Familie in die Berge und freuen uns schon sehr "
    "auf den Urlaub."
)
ENGLISH = "Tomorrow we are going to the mountains with the whole family and we look forward to it."

ASS_HEADER = """[Script Info]
Title: English subtitles by the translation group
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _srt(text):
    return f"1\n00:00:01,000 --> 00:00:05,000\n{text}\n".encode()


def _ass(text):
    return (ASS_HEADER + f"Dialogue: 0,0:00:01.00,0:00:05.00,Default,,0,0,0,,{text}\n").encode()


def _issues(lang, raw, kind, other=None):
    checker = language_mislabel if kind == TargetKind.SIDECAR else container_metadata_drift
    embedded = kind == TargetKind.EMBEDDED

    def target(tag, content):
        return Target(
            kind=kind,
            path="/m/x.mkv" if embedded else f"/m/x.{tag}.srt",
            stream_index=0 if embedded else None,
            lang=tag,
            codec="subrip",
            raw=content,
        )

    targets = [target(lang, raw)] + ([target(*other)] if other else [])
    return checker.detect(ScanContext(episode_id=1, video_path="/m/x.mkv", targets=targets))


KINDS = [TargetKind.SIDECAR, TargetKind.EMBEDDED]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("pt-br", PORTUGUESE),
        ("pt-BR", PORTUGUESE),
        ("es-419", SPANISH),
        ("it", ITALIAN),
        ("ita", ITALIAN),
    ],
)
def test_language_the_detector_does_not_know_is_not_judged(kind, lang, text):
    assert _issues(lang, _srt(text), kind) == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lang", ["de", "ger"])
def test_german_ass_is_judged_by_its_dialogue(kind, lang):
    assert _issues(lang, _ass(GERMAN), kind) == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("build", [_srt, _ass])
@pytest.mark.parametrize(("lang", "text"), [("de", ENGLISH), ("en-US", GERMAN), ("eng", GERMAN)])
def test_wrong_german_or_english_tag_is_still_found(kind, build, lang, text):
    assert len(_issues(lang, build(text), kind)) == 1


@pytest.mark.parametrize("second", ["ger", "deu", "und", ""])
def test_same_file_under_another_spelling_is_no_wrong_language(second):
    raw = _srt(GERMAN)
    assert _issues("de", raw, TargetKind.SIDECAR, other=(second, raw)) == []
