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
