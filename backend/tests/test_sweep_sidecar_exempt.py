"""A sidecar the stream sweep wrote is not trashed by the extract pipeline (review 5 #1).

The sweep writes a sidecar for every text track, also in languages the profile does
not keep, and may then take the track out of the container. The extract pipeline
trashes every sidecar outside the profile: the only copy of the track ended up in the
trash, and the next sweep had nothing left to extract.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import embedded_sweep as sweep
from services.embedded_extractor import trash_unwanted_sidecars
from services.foreign_tracks.sidecars import record_sweep_origin, sweep_kept_languages

SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"


@pytest.fixture
def video(tmp_path, monkeypatch):
    path = tmp_path / "Show - S01E01.mkv"
    path.write_bytes(b"x" * 64)
    settings = SimpleNamespace(remux_trash_dir=str(tmp_path / "trash"))
    monkeypatch.setattr("services.embedded_extractor.get_settings", lambda: settings)
    return str(path)


def _sidecar(video, lang):
    path = f"{video[:-4]}.{lang}.srt"
    with open(path, "w") as fh:
        fh.write(SRT)
    return path


def test_a_sweep_sidecar_outside_the_profile_survives_the_extract_pipeline(app_ctx, video):
    import os

    swept, stray = _sidecar(video, "fr"), _sidecar(video, "it")
    assert record_sweep_origin(video, "fre") is True
    assert trash_unwanted_sidecars(video, {"de"}) == 1
    assert os.path.exists(swept)
    assert not os.path.exists(stray)


def test_the_exemption_is_per_video(app_ctx, video):
    import os

    record_sweep_origin("/media/another.mkv", "fr")
    stray = _sidecar(video, "fr")
    assert trash_unwanted_sidecars(video, {"de"}) == 1
    assert not os.path.exists(stray)


def test_nothing_is_trashed_when_the_origins_cannot_be_read(app_ctx, video):
    import os

    stray = _sidecar(video, "it")
    with patch(
        "services.foreign_tracks.sidecars.sweep_kept_languages", side_effect=RuntimeError("db")
    ):
        assert trash_unwanted_sidecars(video, {"de"}) == 0
    assert os.path.exists(stray)


def test_recording_twice_keeps_one_row(app_ctx, video):
    from db.models.providers import SidecarOrigin
    from extensions import db

    assert record_sweep_origin(video, "fr") and record_sweep_origin(video, "fre")
    assert sweep_kept_languages(video) == {"fr"}
    assert db.session.query(SidecarOrigin).filter_by(video_path=video, origin="sweep").count() == 1


def test_the_sweep_vouches_for_what_it_extracts_outside_the_profile(app_ctx, video):
    """Extraction records the sweep origin for the unwanted language only."""
    base = video[:-4]
    plan = sweep.VideoPlan(video=video, keep_langs={"de"})
    for index, lang in enumerate(("fr", "de")):
        plan.tracks.append(
            sweep.TrackPlan(
                stream_index=index + 2,
                sub_index=index,
                language=lang,
                raw_language=lang,
                codec="subrip",
                fmt="srt",
                kind="full",
                title="",
                extract=True,
                sidecar=f"{base}.{lang}.srt",
            )
        )
    extracted = [{"output_path": t.sidecar, "language": t.language} for t in plan.tracks]
    with (
        patch("services.embedded_extractor.extract_streams", return_value=(True, [], extracted)),
        patch("services.embedded_extractor._finish_extracted_sidecar"),
        patch("services.media_ids.series_key_for_item", return_value=None),
    ):
        assert sweep._extract_tracks({"file_path": video}, plan) == 2
    assert sweep_kept_languages(video) == {"fr"}
