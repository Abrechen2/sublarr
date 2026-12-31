from services.sidecar_scan import scan_subtitle_sidecars
from services.studio_export import list_exports, target_for, wanted_export

TEXT = "1\n00:00:01,000 --> 00:00:04,000\nGuten Morgen!\n\n2\n00:00:04,500 --> 00:00:07,000\nWir gehen jetzt nach Hause.\n"


def test_studio_visibility_and_roles(tmp_path):
    video = tmp_path / "Film.mkv"
    video.touch()
    for role in ["sign", "song", "forced"]:
        target_for(video, "de", role, "srt").write_text(TEXT)
    assert wanted_export(video, "de", "full") is None
    assert wanted_export(video, "de", "forced") == "srt"
    path = target_for(video, "de", "dialog", "srt")
    path.write_text(TEXT)
    assert wanted_export(video, "de", "full") == "srt"
    assert wanted_export(video, "en", "full") is None
    assert not scan_subtitle_sidecars(str(video))
    assert len(list_exports(video)) == 4
    (tmp_path / "Film.studio.mkv").touch()
    assert wanted_export(video, "de", "full") is None


def test_reject_empty_or_linked_exports(tmp_path):
    video = tmp_path / "Film.mkv"
    video.touch()
    path = target_for(video, "de", "dialog", "srt")
    path.touch()
    assert wanted_export(video, "de", "full") is None
    path.unlink()
    path.symlink_to(video)
    assert wanted_export(video, "de", "full") is None


def test_studio_is_excluded_from_duplicate_and_stream_candidates(tmp_path):
    from types import SimpleNamespace

    from services.duplicate_dialogue_audit import _sidecars
    from services.foreign_tracks.select import MODE_ONE, SIDECAR_DROP
    from services.foreign_tracks.sidecars import _identify, real_sidecar_languages
    from services.foreign_tracks.sweep import _real_sidecars_for_policy

    video = tmp_path / "Film.mkv"
    video.touch()
    paths = [target_for(video, "de", role, "srt") for role in ["dialog", "forced", "sign", "song"]]
    for path in paths:
        path.write_text(TEXT)
        assert _identify(str(path)) is None
    assert not list(_sidecars(str(video)))
    assert not real_sidecar_languages(str(video), {"de"})
    assert not _real_sidecars_for_policy(
        str(video), ["de"], SimpleNamespace(mode=MODE_ONE, sidecar_policy=SIDECAR_DROP)
    )
    assert all(f.read_text() == TEXT for f in paths)


def test_wanted_export_recognizes_aliases_and_case_without_confusing_roles(tmp_path):
    video = tmp_path / "Film.mkv"
    video.touch()
    (tmp_path / "Film.studio.GER.FORCED.SRT").write_text(TEXT)
    assert wanted_export(video, "de", "forced") == "srt"
    assert wanted_export(video, "de", "full") is None
    (tmp_path / "Film.studio.DEU.SRT").write_text(TEXT)
    assert wanted_export(video, "de", "full") == "srt"
    assert wanted_export(video, "fr", "full") is None
