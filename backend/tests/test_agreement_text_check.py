"""Optional text tiebreaker for borderline language-agreement findings.

Off by default and never the primary signal: only findings whose timing lift is
borderline are checked, at most ``max_checks`` per request, with the first few
dialogue lines of one side translated into the other's language and compared.
Nothing here knows a language: any pair works (ja + fr below).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from db.models.core import WantedItem
from extensions import db
from services import agreement_text_check as tc
from services import language_agreement_audit as audit
from services.language_agreement_audit import AgreementFinding


def _ts(seconds: float) -> str:
    ms = int(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _srt(starts: list[float], texts: list[str]) -> bytes:
    return "\n".join(
        f"{i + 1}\n{_ts(t)} --> {_ts(t + 2)}\n{texts[i % len(texts)]}\n"
        for i, t in enumerate(starts)
    ).encode()


def _times(seed: int, n: int = 120) -> list[float]:
    rng = random.Random(seed)
    t, out = 5.0, []
    for _ in range(n):
        t += rng.uniform(2.5, 9.0)
        out.append(round(t, 2))
    return out


JA = [f"こんにちは世界 {i}" for i in range(8)]
FR = [f"bonjour le monde {i}" for i in range(8)]
OTHER_FR = [f"quelle belle journee pour {i * 7}" for i in range(8)]


class FakeTranslator:
    """Stands in for the configured backend: ja <-> fr for the known lines, gibberish otherwise."""

    def __init__(self, available=True):
        self.available = available
        self.calls: list[tuple[list[str], str, str]] = []

    def __call__(self, lines, source_lang, target_lang):
        self.calls.append((list(lines), source_lang, target_lang))
        if not self.available:
            return None
        if source_lang == "ja":
            return [FR[JA.index(line)] if line in JA else "zzz" for line in lines]
        return [JA[FR.index(line)] if line in FR else "zzz" for line in lines]


@pytest.fixture
def library(app_ctx, tmp_path, monkeypatch):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "media_path", str(tmp_path), raising=False)
    audit.clear_embedded_cache()
    tc.clear_cache()
    DURATIONS.clear()
    monkeypatch.setattr(audit, "_duration", DURATIONS.get)
    return tmp_path


#: Every test video ends half a second after the last line of its earliest-ending
#: sidecar: a sidecar shifted by seconds runs past the end, which names it.
DURATIONS: dict[str, float] = {}


def _video(folder, name, sidecars: dict[str, tuple[list[float], list[str]]]):
    video = folder / f"{name}.mkv"
    video.write_bytes(b"x")
    DURATIONS[str(video)] = min(starts[-1] for starts, _texts in sidecars.values()) + 0.5
    for lang, (starts, texts) in sidecars.items():
        (folder / f"{name}.{lang}.srt").write_bytes(_srt(starts, texts))
    now = datetime.now(UTC)
    db.session.add(
        WantedItem(
            item_type="episode",
            title=name,
            file_path=str(video),
            target_language="fr",
            status="wanted",
            added_at=now,
            updated_at=now,
        )
    )
    db.session.commit()
    return str(video)


def _other_episode(seed: int, fits: list[float]) -> list[float]:
    """Another episode's lines, the last two starting after the video of ``fits`` ended."""
    return [t for t in _times(seed) if t < fits[-1]] + [fits[-1] + 10, fits[-1] + 14]


def test_any_pair_of_languages_is_compared_by_timing_alone(library):
    japanese = _times(1)
    video = _video(
        library, "Show - S01E01", {"ja": (japanese, JA), "fr": (_other_episode(2, japanese), FR)}
    )
    (finding,) = audit.scan_language_agreement()
    assert finding.video == video
    assert (finding.language_a, finding.language_b) == ("fr", "ja")
    assert finding.text_check is None


def test_a_matching_ja_fr_pair_is_not_reported(library):
    times = _times(3)
    _video(library, "Show - S01E02", {"ja": (times, JA), "pt-BR": ([t + 0.2 for t in times], FR)})
    assert audit.scan_language_agreement() == []


def _finding(lift: float, **over) -> AgreementFinding:
    base = dict(
        video="/m/x.mkv", language_a="ja", language_b="fr", sidecar_a="/m/x.ja.srt",
        sidecar_b="/m/x.fr.srt", share=0.2, baseline=0.2 - lift, lift=lift, offset_s=None,
        lines_a=100, lines_b=100,
    )  # fmt: skip
    return AgreementFinding(**{**base, **over})


def test_borderline_is_the_band_just_under_the_timing_threshold():
    assert tc.is_borderline(_finding(0.10))
    assert tc.is_borderline(_finding(-0.2, offset_s=6.0))
    assert not tc.is_borderline(_finding(0.01))
    assert not tc.is_borderline(_finding(0.2))


def test_same_text_after_translation_is_similar_and_other_text_is_not():
    assert tc.text_similarity(FR[:4], FR) > 0.9
    assert tc.text_similarity(FR[:4], OTHER_FR) < 0.5
    assert tc.text_similarity([], FR) == 0.0


def test_the_check_translates_the_first_lines_of_one_side_into_the_others_language(library):
    times = _times(4)
    # Different cut: same words, but the times do not line up (borderline by construction).
    video = _video(
        library,
        "Show - S01E03",
        {"ja": (times, JA), "fr": ([t + 3.0 for t in times], FR)},
    )
    fake = FakeTranslator()
    with patch.object(tc, "MAX_LINES", 3):
        (finding,) = audit.scan_language_agreement(text_check=True, translate=fake)
    assert finding.video == video
    assert finding.text_check["status"] == "similar"
    assert finding.text_check["similarity"] > 0.9
    assert fake.calls == [(FR[:3], "fr", "ja")]  # the named file's lines, into the other language


def test_different_text_is_reported_as_different(library):
    times = _times(5)
    _video(
        library, "Show - S01E04", {"ja": (times, JA), "fr": ([t + 3.0 for t in times], OTHER_FR)}
    )
    (finding,) = audit.scan_language_agreement(text_check=True, translate=FakeTranslator())
    assert finding.text_check["status"] == "different"


def test_without_a_backend_the_finding_says_translation_unavailable(library):
    times = _times(6)
    _video(library, "Show - S01E05", {"ja": (times, JA), "fr": ([t + 3.0 for t in times], FR)})
    (finding,) = audit.scan_language_agreement(text_check=True, translate=FakeTranslator(False))
    assert finding.text_check == {"status": "unavailable", "similarity": None}


def test_it_is_off_unless_asked_for(library):
    times = _times(7)
    _video(library, "Show - S01E06", {"ja": (times, JA), "fr": ([t + 3.0 for t in times], FR)})
    fake = FakeTranslator()
    with patch.object(tc, "default_translator", fake):
        (finding,) = audit.scan_language_agreement()
    assert finding.text_check is None
    assert fake.calls == []


def test_a_clear_timing_miss_is_never_text_checked(library):
    japanese = _times(8)
    _video(
        library, "Show - S01E07", {"ja": (japanese, JA), "fr": (_other_episode(9, japanese), FR)}
    )
    fake = FakeTranslator()
    (finding,) = audit.scan_language_agreement(text_check=True, translate=fake)
    assert finding.text_check is None
    assert fake.calls == []


def test_the_cap_per_request_and_the_cache_per_path_and_mtime(library):
    for n in range(3):
        times = _times(20 + n)
        _video(
            library, f"Show - S01E1{n}", {"ja": (times, JA), "fr": ([t + 3.0 for t in times], FR)}
        )
    fake = FakeTranslator()
    with patch.object(tc, "MAX_CHECKS", 2):
        findings = audit.scan_language_agreement(text_check=True, translate=fake)
        assert len(fake.calls) == 2
        assert sorted(f.text_check["status"] for f in findings) == ["similar", "similar", "skipped"]
        findings = audit.scan_language_agreement(text_check=True, translate=fake)
        assert len(fake.calls) == 3  # two came from the cache, the third was checked now
    assert all(f.text_check["status"] == "similar" for f in findings)


def test_the_route_takes_the_flag(library):
    times = _times(30)
    _video(library, "Show - S01E20", {"ja": (times, JA), "fr": ([t + 3.0 for t in times], FR)})
    from flask import current_app

    c = current_app.test_client()
    url = "/api/v1/repair/language-agreement"
    with patch("services.background_tasks.submit_background", side_effect=lambda fn: fn()):
        assert c.post(f"{url}/run", json={}).status_code == 202
        off = c.get(url).get_json()
        assert off["findings"][0]["text_check"] is None
        with patch.object(tc, "default_translator", FakeTranslator()):
            c.post(f"{url}/run", json={"text_check": True})
        on = c.get(url).get_json()
    assert on["findings"][0]["text_check"]["status"] == "similar"
    assert on["params"]["text_check"] is True


def test_an_embedded_side_is_checked_from_its_cached_head(library):
    times = _times(40)
    _video(library, "Show - S01E30", {"ja": (times, JA)})
    stream = {
        "sub_index": 0,
        "codec": "subrip",
        "lang": "fra",
        "title": "",
        "forced": False,
        "default": False,
    }
    shifted = [t + 3.0 for t in times]
    with (
        patch("services.subtitle_health.raw_io.list_subtitle_streams", lambda v: [stream]),
        patch(
            "services.subtitle_health.raw_io.extract_track_raw", lambda v, i, c: _srt(shifted, FR)
        ),
    ):
        (finding,) = audit.scan_language_agreement(text_check=True, translate=FakeTranslator())
    assert (finding.source_b, finding.language_a, finding.language_b) == ("embedded", "ja", "fr")
    assert finding.text_check["status"] == "similar"
