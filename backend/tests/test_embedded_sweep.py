"""Stream sweep: plan, verification, refusal and scoping (services/embedded_sweep.py)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import embedded_sweep as sweep
from services.foreign_tracks.select import TrackPolicy

ASS = (
    "[Script Info]\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, "
    "MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hi\n"
)


ASS_HEAD = (
    "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
    "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,"
    "0,0,1,2,2,2,10,10,10,1\n\n[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
)


def _stream(index, codec, lang, title="", default=False):
    return {
        "index": index,
        "codec_type": "subtitle",
        "codec_name": codec,
        "tags": {"language": lang, **({"title": title} if title else {})},
        "disposition": {"default": int(default)},
    }


def _rules(*keep):
    from config_language_data import _get_language_tags

    tags = set()
    for code in keep:
        tags.update(_get_language_tags(code))
    return sweep.KeepRules(
        keep_langs=set(keep), keep_tags=tags, keep_und=False, policy=TrackPolicy()
    )


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "Show - S01E01.mkv"
    path.write_bytes(b"x" * 64)
    return str(path)


def _plan(video, streams, *keep):
    return sweep.plan_streams(video, streams, _rules(*keep))


def _by_index(plan):
    return {t.stream_index: t for t in plan.tracks}


# --- plan correctness -----------------------------------------------------------------


def test_plan_ja_fr_pt_br_nothing_hard_coded_to_de_en(video):
    streams = [
        _stream(2, "ass", "jpn"),
        _stream(3, "subrip", "fre"),
        _stream(4, "mov_text", "pt-BR"),
        _stream(5, "ass", "ger"),
    ]
    plan = _plan(video, streams, "fr")
    tracks = _by_index(plan)
    base = video[: -len(".mkv")]
    assert tracks[3].sidecar == f"{base}.fr.srt" and tracks[3].extract
    # the wanted language is extracted and kept; the others go without a sidecar
    assert tracks[3].action == "extract"
    assert tracks[2].action == tracks[4].action == tracks[5].action == "remove"
    assert not (tracks[2].extract or tracks[4].extract or tracks[5].extract)


def test_wanted_set_follows_the_profile_not_german_english(video):
    streams = [_stream(2, "ass", "jpn"), _stream(3, "ass", "eng")]
    plan = _plan(video, streams, "ja")
    tracks = _by_index(plan)
    assert tracks[2].action == "extract"
    assert tracks[3].action == "remove"


def test_existing_sidecar_is_not_extracted_again(video):
    open(video[:-4] + ".en.ass", "w").write(ASS)
    plan = _plan(video, [_stream(2, "ass", "eng"), _stream(3, "ass", "ger")], "de")
    tracks = _by_index(plan)
    assert not tracks[2].extract and tracks[2].reason == "unwanted_language"
    assert tracks[2].action == "remove"
    assert tracks[3].action == "extract"


def test_empty_sidecar_is_reported_not_overwritten(video):
    open(video[:-4] + ".en.srt", "w").close()
    plan = _plan(video, [_stream(2, "subrip", "eng")], "en")
    track = plan.tracks[0]
    assert track.action == "skip" and track.reason == "sidecar_unusable"
    assert not track.extract and not track.remove


def test_image_tracks_are_skipped_and_reported(video):
    plan = _plan(video, [_stream(2, "hdmv_pgs_subtitle", "eng"), _stream(3, "ass", "eng")], "en")
    tracks = _by_index(plan)
    assert tracks[2].action == "skip" and tracks[2].reason == "image_format"
    assert not tracks[2].remove


def test_an_image_track_of_an_unwanted_language_is_removed_too(video):
    plan = _plan(video, [_stream(2, "hdmv_pgs_subtitle", "fre"), _stream(3, "ass", "ger")], "de")
    tracks = _by_index(plan)
    assert tracks[2].remove and tracks[2].reason == "unwanted_language"
    assert not tracks[3].remove


def test_forced_variant_and_duplicates_have_no_sidecar_name(video):
    streams = [
        _stream(2, "ass", "eng", title="Signs & Songs"),
        _stream(3, "ass", "eng", title="Full"),
        _stream(4, "ass", "eng", title="Full 2"),
    ]
    tracks = _by_index(_plan(video, streams, "en"))
    assert tracks[2].action == "skip" and tracks[2].reason == "forced_variant"
    assert tracks[3].extract
    assert tracks[4].action == "skip" and tracks[4].reason == "duplicate_language_format"
    assert not tracks[2].remove and not tracks[4].remove


def test_unknown_and_und_tags_are_never_removed(video):
    streams = [_stream(2, "ass", "und"), _stream(3, "ass", "xx"), _stream(4, "ass", "eng")]
    tracks = _by_index(_plan(video, streams, "de"))
    assert not tracks[2].remove and not tracks[3].remove
    assert tracks[4].remove


def test_never_removes_the_last_subtitle_track(video):
    plan = _plan(video, [_stream(2, "ass", "eng")], "de")
    assert plan.remove_blocked == "last_subtitle_track"
    assert not any(t.remove for t in plan.tracks)
    assert plan.tracks[0].action == "keep" and not plan.tracks[0].extract


def test_all_tracks_unwanted_removes_none(video):
    plan = _plan(video, [_stream(2, "ass", "eng"), _stream(3, "subrip", "jpn")], "de")
    assert plan.remove_blocked == "last_subtitle_track"
    assert not any(t.remove for t in plan.tracks)


def test_forced_and_sdh_tracks_of_an_unwanted_language_are_removed(video):
    """Only the kept languages keep their variants: forced and SDH of any other go."""
    streams = [
        _stream(2, "ass", "ger"),
        _stream(3, "ass", "fre", title="Forced"),
        _stream(4, "subrip", "fre", title="SDH"),
        _stream(5, "ass", "fre"),
    ]
    plan = _plan(video, streams, "de")
    tracks = _by_index(plan)
    assert [tracks[i].remove for i in (3, 4, 5)] == [True, True, True]
    assert not tracks[2].remove and plan.remove_blocked == ""


def test_unresolved_rules_never_remove(video):
    plan = sweep.plan_streams(video, [_stream(2, "ass", "eng"), _stream(3, "ass", "ger")], None)
    assert plan.remove_blocked == "profile_unresolved"
    assert not any(t.remove for t in plan.tracks)
    assert plan.tracks[0].extract  # extraction does not depend on the profile


# --- execution ------------------------------------------------------------------------


@pytest.fixture
def settings_on(monkeypatch, tmp_path):
    s = SimpleNamespace(
        media_path=str(tmp_path),
        embedded_sweep_allow_extract=True,
        embedded_sweep_allow_remove=True,
        foreign_track_min_file_age_s=0,
        foreign_track_sweep_max_file_gb=0,
        remux_use_reflink=False,
        remux_trash_dir=".sublarr",
        cleanup_foreign_tracks_keep_und=False,
        enable_subtitle_repair=False,
    )
    monkeypatch.setattr("config.get_settings", lambda: s)
    return s


def _item(video):
    return {"file_path": video, "sonarr_series_id": 7, "instance_name": None}


TWO_TRACKS = [_stream(2, "ass", "eng"), _stream(3, "ass", "ger")]


def _two_track_plan(video):
    return _plan(video, TWO_TRACKS, "de")


def _ass(lines, start=1.0, step=3.0, text="Line"):
    """An ASS file with ``lines`` dialogue lines, one every ``step`` seconds."""

    def stamp(t):
        return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

    body = "".join(
        f"Dialogue: 0,{stamp(start + i * step)},{stamp(start + i * step + 2)},Default,,0,0,0,,"
        f"{text} {i}\n"
        for i in range(lines)
    )
    return ASS_HEAD + body


def _patch_pipeline(plan_for, *, track, removed, streams=None, vouch=True):
    """Patch probing, extraction and remux; the container track holds the ``track`` text."""

    def extract(_video, _info, out):
        with open(out, "w") as fh:
            fh.write(track)

    return [
        patch.object(sweep, "plan_video", side_effect=lambda item, use_cache=True: plan_for()),
        patch.object(sweep, "_probe", return_value={"streams": streams or TWO_TRACKS}),
        patch("ass_utils.extract_subtitle_stream", side_effect=extract),
        patch.object(
            sweep,
            "_remove_streams",
            side_effect=lambda v, s, *, expected_identity: removed.append(s) or "/bak",
        ),
        patch.object(sweep, "_extract_tracks", return_value=1),
        patch.object(sweep, "_vouch", return_value=vouch),
    ]


def _run(video, plan_for, **kw):
    removed = []
    sidecar = kw.pop("sidecar", None) or _ass(kw.pop("sidecar_lines", 100))
    track = kw.pop("track", None)
    if track is None:
        track = _ass(kw.pop("track_lines", 100))
    patches = _patch_pipeline(
        plan_for,
        track=track,
        removed=removed,
        streams=kw.pop("streams", None),
        vouch=kw.pop("vouch", True),
    )
    for p in patches:
        p.start()
    try:
        # the English sidecar exists on disk, so the plan only has to remove the track
        open(video[:-4] + ".en.ass", "w").write(sidecar)
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False, **kw)
    finally:
        for p in patches:
            p.stop()
    return result, removed


def test_removes_an_unwanted_track_without_any_sidecar(video, settings_on):
    result, removed = _run(video, lambda: _two_track_plan(video))
    assert removed == [[(2, 0)]]
    assert result.removed == 1 and result.kept_unverified == 0


def test_a_container_rewritten_during_verification_is_not_remuxed(video, settings_on):
    """Review 5 #6: index 2 now names another track — nothing is removed."""
    changed = [_stream(2, "ass", "ger"), _stream(3, "ass", "eng")]
    result, removed = _run(video, lambda: _two_track_plan(video), streams=changed)
    assert removed == [] and result.removed == 0
    assert (result.status, result.detail) == ("skipped", "streams_changed")


def test_a_failed_re_probe_removes_nothing(video, settings_on):
    patches = _patch_pipeline(lambda: _two_track_plan(video), track=_ass(100), removed=[])
    for p in patches:
        p.start()
    try:
        open(video[:-4] + ".en.ass", "w").write(_ass(100))
        with patch.object(sweep, "_probe", side_effect=RuntimeError("ffprobe died")):
            result = sweep.apply_plan(_item(video), extract=False, remove=True, dry_run=False)
    finally:
        for p in patches:
            p.stop()
    assert result.removed == 0 and result.detail == "streams_changed"


def test_dry_run_changes_nothing(video, settings_on):
    with (
        patch.object(sweep, "_extract_tracks") as extract,
        patch.object(sweep, "_remove_streams") as remove,
        patch.object(
            sweep,
            "_probe",
            return_value={"streams": [_stream(2, "ass", "eng"), _stream(3, "ass", "ger")]},
        ),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
    ):
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=True)
    assert result.status == "dry_run"
    extract.assert_not_called()
    remove.assert_not_called()
    assert os.listdir(os.path.dirname(video)) == [os.path.basename(video)]


def test_dry_run_needs_no_setting(video, monkeypatch):
    s = SimpleNamespace(
        embedded_sweep_allow_extract=False,
        embedded_sweep_allow_remove=False,
        foreign_track_sweep_max_file_gb=0,
    )
    monkeypatch.setattr("config.get_settings", lambda: s)
    with (
        patch.object(sweep, "_probe", return_value={"streams": [_stream(2, "ass", "eng")]}),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
    ):
        assert (
            sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=True).status
            == "dry_run"
        )


@pytest.mark.parametrize(
    ("extract", "remove", "code"),
    [
        (True, False, "extract_disabled"),
        (False, True, "remove_disabled"),
        (True, True, "extract_disabled"),
    ],
)
def test_settings_off_refuses_a_real_run(video, monkeypatch, extract, remove, code):
    s = SimpleNamespace(embedded_sweep_allow_extract=False, embedded_sweep_allow_remove=False)
    monkeypatch.setattr("config.get_settings", lambda: s)
    with (
        patch.object(sweep, "_remove_streams") as rm,
        patch.object(sweep, "_extract_tracks") as ex,
        pytest.raises(sweep.SweepRefusedError) as err,
    ):
        sweep.apply_plan(_item(video), extract=extract, remove=remove, dry_run=False)
    assert err.value.code == code
    rm.assert_not_called()
    ex.assert_not_called()


def test_remove_needs_its_own_setting_even_when_extract_is_on(video, settings_on):
    settings_on.embedded_sweep_allow_remove = False
    with pytest.raises(sweep.SweepRefusedError) as err:
        sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    assert err.value.code == "remove_disabled"


def test_a_video_written_to_right_now_is_skipped(video, settings_on):
    settings_on.foreign_track_min_file_age_s = 600
    with (
        patch.object(sweep, "_probe", return_value={"streams": [_stream(2, "ass", "eng")]}),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
        patch.object(sweep, "_remove_streams") as rm,
        patch.object(sweep, "_extract_tracks") as ex,
    ):
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    assert result.status == "skipped" and result.detail == "recently_modified"
    rm.assert_not_called()
    ex.assert_not_called()


def test_remux_refusal_is_not_counted_as_removed(video, settings_on):
    result, removed = _run(video, lambda: _two_track_plan(video))
    assert removed == [[(2, 0)]]
    with (
        patch.object(sweep, "_remove_streams", return_value=None),
        patch.object(sweep, "_probe", return_value={"streams": TWO_TRACKS}),
        patch.object(sweep, "_vouch", return_value=True),
    ):
        plan = _two_track_plan(video)
        result = sweep.VideoResult(video=video)
        sweep._remove_planned(plan, result, sweep.remux.file_identity(video))
    assert result.removed == 0 and result.detail == "remux_skipped"


# --- scoping --------------------------------------------------------------------------


def _listing(instance=None, **_scope):
    """A fake library: series 5 on two instances, series 6 on the default one."""
    full = {
        "|sonarr|5": ["/m/a/ep1.mkv"],
        "second|sonarr|5": ["/m/b/ep1.mkv"],
        "|sonarr|6": ["/m/c/ep1.mkv"],
        "|standalone|5": ["/m/s/ep1.mkv"],
    }
    if instance:
        return {k: v for k, v in full.items() if k.startswith(f"{instance}|")}
    return full


@pytest.fixture
def library():
    with patch("services.library_videos.library_videos", side_effect=_listing):
        yield


def test_videos_without_a_wanted_row_are_listed_and_planned(app_ctx, library, video):
    # no WantedItem row exists at all: the library listing alone finds the video
    items = sweep.list_videos({"type": "all"})
    assert "/m/a/ep1.mkv" in [i["file_path"] for i in items]
    item = {"file_path": video, "sonarr_series_id": 5, "instance_name": None}
    with (
        patch.object(sweep, "_probe", return_value={"streams": [_stream(2, "ass", "eng")]}),
        patch.object(sweep, "resolve_rules", return_value=_rules("en")),
    ):
        plan = sweep.plan_video(item)
    assert plan.tracks[0].language == "en" and plan.tracks[0].extract


def test_series_scope_is_instance_scoped(app_ctx, library):
    # ids are only unique per instance: series 5 of "second" is another series than the default's
    main = sweep.list_videos({"type": "series", "series_id": 5, "instance": None})
    with (
        patch("config.get_sonarr_instances", return_value=[{"name": "main"}, {"name": "second"}]),
        patch("services.instance_scope.default_instance_name", return_value="main"),
    ):
        second = sweep.list_videos({"type": "series", "series_id": 5, "instance": "second"})
        main_named = sweep.list_videos({"type": "series", "series_id": 5, "instance": "main"})
    assert [i["file_path"] for i in main_named] == ["/m/a/ep1.mkv"]
    standalone = sweep.list_videos({"type": "series", "series_id": -5})
    assert [i["file_path"] for i in main] == ["/m/a/ep1.mkv"]
    assert [i["file_path"] for i in second] == ["/m/b/ep1.mkv"]
    assert second[0]["instance_name"] == "second" and second[0]["sonarr_series_id"] == 5
    assert [i["file_path"] for i in standalone] == ["/m/s/ep1.mkv"]
    assert standalone[0]["standalone_series_id"] == 5 and standalone[0]["sonarr_series_id"] is None


def test_video_scope_only_reaches_listed_files(app_ctx, library):
    assert sweep.list_videos({"type": "video", "path": "/etc/passwd"}) == []
    assert len(sweep.list_videos({"type": "video", "path": "/m/a/ep1.mkv"})) == 1


def test_resolve_rules_refuses_when_the_title_switched_cleanup_off(app_ctx):
    with patch("services.foreign_track_cleanup._get_title_override", return_value=False):
        assert sweep.resolve_rules({"file_path": "/x.mkv", "sonarr_series_id": 1}) is None


def test_resolve_rules_refuses_when_the_profile_is_unresolvable(app_ctx):
    with (
        patch("services.foreign_track_cleanup._get_title_override", return_value=None),
        patch("services.foreign_track_cleanup.cleanup_keep_languages", return_value=None),
    ):
        assert sweep.resolve_rules({"file_path": "/x.mkv", "sonarr_series_id": 1}) is None


def test_resolve_rules_keeps_profile_and_always_keep_languages(app_ctx):
    with (
        patch("services.foreign_track_cleanup._get_title_override", return_value=None),
        patch("services.foreign_track_cleanup.cleanup_keep_languages", return_value={"ja"}),
        patch("services.foreign_tracks.policy.resolve_policy", return_value=TrackPolicy()),
    ):
        rules = sweep.resolve_rules({"file_path": "/x.mkv", "sonarr_series_id": 1})
    assert "ja" in rules.keep_langs
    assert "jpn" in rules.keep_tags


# --- review findings (Codex/Copilot, 2026-12-05) -------------------------------------


def test_a_replaced_video_is_not_remuxed_with_the_old_verification(video, settings_on):
    """Sonarr swapped the file during verification; the new release has the same layout."""
    import os as _os

    removed = []
    patches = _patch_pipeline(
        lambda: _two_track_plan(video), track=_ass(100), removed=removed, streams=None
    )

    real = sweep._streams_unchanged

    def swapped(plan):
        ok = real(plan)
        _os.utime(video, (1_000_000, 1_000_000))  # the file changed after it was planned
        return ok

    patches.append(patch.object(sweep, "_streams_unchanged", side_effect=swapped))
    for p in patches:
        p.start()
    try:
        open(video[:-4] + ".en.ass", "w").write(_ass(100))
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    finally:
        for p in patches:
            p.stop()
    assert removed == []
    assert result.removed == 0 and result.detail == "streams_changed"


def test_a_file_listed_by_two_instances_is_never_trimmed(video):
    with patch("services.library_videos.library_videos") as listing:
        listing.return_value = {"|sonarr|5": [video], "second|sonarr|5": [video]}
        (item,) = sweep.list_videos({"type": "all"})
    assert item["shared"] is True
    with (
        patch.object(sweep, "_probe", return_value={"streams": TWO_TRACKS}),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
    ):
        plan = sweep.plan_video(item)
    assert plan.remove_blocked == "shared_between_instances"
    # a file only one series lists is not marked
    with patch("services.library_videos.library_videos") as listing:
        listing.return_value = {"|sonarr|5": [video]}
        (single,) = sweep.list_videos({"type": "all"})
    assert not single.get("shared")


def test_a_video_outside_the_media_path_is_never_touched(video, settings_on, tmp_path):
    settings_on.media_path = str(tmp_path / "elsewhere")
    with (
        patch.object(sweep, "_extract_tracks") as ex,
        patch.object(sweep, "_remove_streams") as rm,
        patch.object(sweep, "_probe", return_value={"streams": TWO_TRACKS}),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
    ):
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    assert result.status == "failed" and result.detail == "outside_media_path"
    ex.assert_not_called()
    rm.assert_not_called()


def test_a_series_scoped_run_still_sees_a_file_another_series_lists(video):
    with patch("services.library_videos.library_videos") as listing:
        listing.return_value = {"|sonarr|5": [video], "second|sonarr|7": [video]}
        (item,) = sweep.list_videos({"type": "series", "series_id": 5, "instance": None})
    assert item["shared"] is True


def test_the_sweep_fails_closed_without_a_media_path(monkeypatch):
    """An unset media path made the shared boundary check accept every path."""
    from config import get_settings
    from services.embedded_sweep import _inside_library

    monkeypatch.setattr(get_settings(), "media_path", "", raising=False)
    assert _inside_library("/etc/passwd") is False


def test_a_failed_second_plan_reports_a_failure_and_starts_no_remux(video, settings_on):
    first = _two_track_plan(video)
    broken = _plan(video, TWO_TRACKS, "de")
    broken.error = "probe_failed"
    plans = iter([first, broken])
    removed = []
    patches = _patch_pipeline(lambda: next(plans), track=_ass(100), removed=removed)
    for p in patches:
        p.start()
    try:
        open(video[:-4] + ".en.ass", "w").write(_ass(100))
        result = sweep.apply_plan(_item(video), extract=False, remove=True, dry_run=False)
    finally:
        for p in patches:
            p.stop()
    assert removed == []
    assert (result.status, result.detail) == ("failed", "probe_failed")


def test_subtitle_first_probe_must_not_authorize_a_replacement(video, settings_on, tmp_path):
    """A same-layout import during the first probe invalidates extraction and removal."""
    import os

    def probe(path, *, use_cache):
        assert not use_cache
        if not (tmp_path / "old.mkv").exists():
            st = os.stat(path)
            os.rename(path, tmp_path / "old.mkv")
            with open(path, "wb") as stream:
                stream.write(b"y" * st.st_size)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        return {"streams": TWO_TRACKS}

    with (
        patch.object(sweep, "_probe", side_effect=probe),
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
        patch.object(sweep, "_extract_tracks") as extract,
        patch("remux.remove_subtitle_streams") as remove,
    ):
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    assert (result.status, result.detail) == ("skipped", "streams_changed")
    extract.assert_not_called()
    remove.assert_not_called()


def test_subtitle_passes_the_original_file_identity_to_remux(video, settings_on, tmp_path):
    import remux

    expected = remux.file_identity(video)
    real_remove = remux.remove_subtitle_streams

    def swap_then_remove(*args, **kwargs):
        replacement = tmp_path / "replacement.mkv"
        replacement.write_bytes(b"new release")
        replacement.replace(video)
        return real_remove(*args, **kwargs)

    with (
        patch("ass_utils.run_ffprobe", return_value={"streams": TWO_TRACKS}) as probe,
        patch.object(sweep, "resolve_rules", return_value=_rules("de")),
        patch("ass_utils.get_media_streams") as scan,
        patch("remux.remove_subtitle_streams", side_effect=swap_then_remove) as remove,
        patch("remux._detect_backend") as backend,
    ):
        result = sweep.apply_plan(_item(video), extract=False, remove=True, dry_run=False)
    assert result.status == "failed" and result.removed == 0
    assert "changed" in result.detail
    scan.assert_not_called()
    backend.assert_not_called()
    assert len(probe.call_args_list) >= 2
    assert all(call.kwargs["use_cache"] is False for call in probe.call_args_list)
    assert remove.call_args.kwargs["expected_identity"] == expected


def test_subtitle_unverifiable_file_never_starts_sweep(video, settings_on):
    import remux

    with (
        patch("remux.file_identity", side_effect=remux.RemuxError("unreadable")),
        patch("remux.get_media_streams") as probe,
        patch("remux.remove_subtitle_streams") as remove,
    ):
        result = sweep.apply_plan(_item(video), extract=True, remove=True, dry_run=False)
    assert result.status == "failed"
    probe.assert_not_called()
    remove.assert_not_called()
