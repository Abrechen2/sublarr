"""Media replacement and large series must not turn a scan into stale or duplicate work."""

import os
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import ass_probe
from services import wanted_item_scanner as scanner
from services.media_io_gate import MediaGateBusyError, MediaIOGate, media_io_gate


@pytest.mark.parametrize("probe", [ass_probe.get_media_streams, ass_probe.run_ffprobe])
@pytest.mark.parametrize("replace", ["preserve_mtime", "append", "vanish"])
def test_probe_discards_changed_media(probe, replace, tmp_path):
    path = tmp_path / "movie.mkv"
    path.write_bytes(b"old")

    def exchange(*_args, **_kwargs):
        if replace == "preserve_mtime":
            new = tmp_path / "new"
            new.write_bytes(b"new")
            stamp = path.stat().st_mtime_ns
            os.utime(new, ns=(stamp, stamp))
            os.replace(new, path)
        elif replace == "append":
            with path.open("ab") as file:
                file.write(b"more")
        else:
            path.unlink()
        return SimpleNamespace(returncode=0, stdout='{"streams": [{"codec_type": "audio"}]}')

    with (
        patch(
            "ass_probe.get_settings", return_value=SimpleNamespace(scan_metadata_engine="ffprobe")
        ),
        patch("db.cache.get_ffprobe_cache", return_value=None),
        patch("db.cache.set_ffprobe_cache") as store,
        patch("ass_probe.subprocess.run", side_effect=exchange),
    ):
        with pytest.raises(RuntimeError, match="changed"):
            probe(str(path))
        store.assert_not_called()


def test_multiepisode_file_is_probed_once():
    with (
        patch.object(
            scanner, "get_settings", return_value=SimpleNamespace(scan_metadata_max_workers=1)
        ),
        patch.object(scanner, "get_media_streams", return_value={"streams": []}) as probe,
    ):
        result = scanner.batch_probe(["a.mkv", "a.mkv", "b.mkv"])
    assert sorted(call.args[0] for call in probe.call_args_list) == ["a.mkv", "b.mkv"]
    assert result == {"a.mkv": {"streams": []}, "b.mkv": {"streams": []}}


def test_abort_does_not_schedule_a_whole_library():
    paths = [f"{i}.mkv" for i in range(1000)]
    stop = threading.Event()

    def stop_after_first(*_args):
        stop.set()
        return {"streams": []}

    with (
        patch.object(
            scanner, "get_settings", return_value=SimpleNamespace(scan_metadata_max_workers=1)
        ),
        patch.object(scanner, "current_event", return_value=stop),
        patch.object(scanner, "get_media_streams", side_effect=stop_after_first),
        patch.object(
            scanner, "submit_with_run_label", wraps=scanner.submit_with_run_label
        ) as submit,
    ):
        result = scanner.batch_probe(paths)
    assert submit.call_count == 1
    assert result[paths[0]] == {"streams": []}
    assert set(result) == set(paths)
    assert all(result[p] is scanner.PROBE_REFUSED for p in paths[1:])


def test_refused_movie_probe_does_not_overwrite_wanted(tmp_path):
    path = tmp_path / "a.mkv"
    path.touch()
    movie = {"hasFile": True, "id": 1, "title": "a", "movieFile": {"path": str(path)}}
    settings = MagicMock(
        use_embedded_subs=True, target_language="de", target_language_name="German"
    )
    with (
        patch.object(scanner, "map_path", return_value=str(path)),
        patch.object(scanner, "get_movie_profile", return_value={}),
        patch.object(scanner, "get_media_streams", return_value={"streams": []}) as probe,
        patch.object(scanner, "_note_analyzing") as note,
        patch.object(scanner, "upsert_wanted_item", return_value=(1, True)) as upsert,
        patch.object(media_io_gate, "slot", side_effect=MediaGateBusyError("busy")),
        patch.object(scanner, "detect_existing_target_for_lang", return_value=None),
        patch("db.wanted.get_wanted_ids_of_kind", return_value=[]),
    ):
        result = scanner.scan_radarr_movie(MagicMock(), movie, settings)
    probe.assert_not_called()
    upsert.assert_not_called()
    note.assert_called_once_with(str(path))
    assert result == (0, 0, {str(path)})


def test_stable_probe_refreshes_bad_cache_and_reuses_valid_data(tmp_path):
    path = tmp_path / "stable.mkv"
    path.touch()
    empty = {"streams": []}
    with (
        patch("db.cache.get_ffprobe_cache", side_effect=[{"error": "failed"}, empty]),
        patch("db.cache.set_ffprobe_cache") as store,
        patch(
            "ass_probe.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout='{"streams":[]}'),
        ) as run,
    ):
        for _ in range(2):
            assert ass_probe.run_ffprobe(str(path)) == empty
    run.assert_called_once()
    store.assert_called_once_with(str(path), path.stat().st_mtime, empty)


@pytest.mark.parametrize(
    "output", ['{"error": "failed"}', '{"streams": null}', '{"streams":[null]}']
)
def test_json_without_valid_streams_is_not_cached(output, tmp_path):
    path = tmp_path / "bad.mkv"
    path.touch()
    with (
        patch("db.cache.get_ffprobe_cache", return_value=None),
        patch("db.cache.set_ffprobe_cache") as store,
        patch(
            "ass_probe.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=output)
        ),
        pytest.raises(RuntimeError, match="invalid stream list"),
    ):
        ass_probe.run_ffprobe(str(path))
    store.assert_not_called()


def test_parallel_probes_keep_changed_failed_and_empty_files_separate():
    ready = threading.Barrier(2, timeout=5)

    def read(path, use_cache):
        if path in ("changed", "failed"):
            ready.wait()
            if path == "changed":
                raise ass_probe.MediaChangedError("replaced")
            raise RuntimeError("bad file")
        return {"streams": []}

    settings = SimpleNamespace(media_io_max_parallel=2, scan_metadata_max_workers=2)
    with (
        patch.object(scanner, "get_settings", return_value=settings),
        patch("services.media_io_gate.peek_settings", return_value=settings),
        patch("services.media_io_gate.media_io_gate", MediaIOGate(limit=2)),
        patch.object(scanner, "get_media_streams", side_effect=read),
    ):
        result = scanner.batch_probe(["changed", "failed", "ok", "ok"])
    assert result == {"changed": scanner.PROBE_REFUSED, "failed": None, "ok": {"streams": []}}


def test_replacement_does_not_poison_next_lookup(tmp_path, app_ctx):
    """Use the actual SQL cache so the second caller must see the new media."""
    path = tmp_path / "film.mkv"
    path.write_bytes(b"old")

    def exchange(*_args, **_kwargs):
        path.write_bytes(b"updated")
        return SimpleNamespace(returncode=0, stdout='{"streams":[{"codec_type":"subtitle"}]}')

    with (
        patch("ass_probe.subprocess.run", side_effect=exchange),
        pytest.raises(ass_probe.MediaChangedError),
    ):
        ass_probe.run_ffprobe(str(path))

    result = SimpleNamespace(returncode=0, stdout='{"streams":[{"codec_type":"audio"}]}')
    with patch("ass_probe.subprocess.run", return_value=result) as run:
        for _ in range(2):
            assert ass_probe.run_ffprobe(str(path)) == {"streams": [{"codec_type": "audio"}]}
        run.assert_called_once()
