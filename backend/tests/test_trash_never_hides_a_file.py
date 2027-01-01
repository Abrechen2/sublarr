"""A trashed file is in its place or listed, whatever happens in between (#171)."""

import errno
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from services.sidecar_trash import derive_language
from services.trash_actions import TrashBatch
from tests.file_faults import run_and_crash
from tests.test_action_undo_files import media  # noqa: F401 — fixture

_SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"


@pytest.fixture
def pair(media):  # noqa: F811
    paths = [Path(media) / f"Show - S01E0{n}.de.srt" for n in (1, 2)]
    for path in paths:
        path.write_text(_SRT + path.name)
    return paths


def _batches(client):
    return client.get("/api/v1/trash").get_json()["sidecar_batches"]


def _trash(client, *paths):
    body = client.delete(
        "/api/v1/library/subtitles", json={"paths": [str(p) for p in paths]}
    ).get_json()
    assert not body["failed"]
    return body["batch_id"]


def _restore(client, batch_id):
    return client.post(f"/api/v1/library/trash/{batch_id}/restore").get_json()


def test_nothing_is_trashed_when_the_list_cannot_be_written(client, pair):
    full = OSError(errno.ENOSPC, "disk full")
    with patch("utils.atomic_write.atomic_write_bytes", side_effect=full):
        answer = client.delete("/api/v1/library/subtitles", json={"paths": [str(p) for p in pair]})
    assert answer.status_code == 200
    assert answer.get_json()["deleted"] == []
    assert all(p.exists() for p in pair)


_TRASH_ALL = """
from services.trash_actions import TrashBatch
batch = TrashBatch(sys.argv[1])
for path in sys.argv[2:]:
    batch.move(path)
batch.close()
"""


def test_a_run_killed_at_any_step_leaves_every_file_in_place_or_listed(client, media, temp_dir):  # noqa: F811
    # The same name three times: the later ones get another name in the trash.
    paths = [Path(media) / folder / "S01E01.de.srt" for folder in "ABC"]
    for path in paths:
        path.parent.mkdir()
    for step in range(1, 60):
        for path in paths:
            path.write_text(path.parent.name)
        crashed = run_and_crash(_TRASH_ALL, temp_dir, *paths, before_call=step)

        listed = [f for b in _batches(client) for f in b["files"]]
        gone = [str(p) for p in paths if not p.exists()]
        assert sorted(listed) == sorted(gone), step
        for batch in _batches(client):
            assert _restore(client, batch["batch_id"])["failed"] == 0, step
        assert [p.read_text() for p in paths] == ["A", "B", "C"], step
        assert _batches(client) == [], step
        if not crashed:
            break
    assert step > 10 and not crashed


def test_a_big_batch_killed_before_its_end_is_listed_completely(client, media, temp_dir):  # noqa: F811
    paths = [Path(media) / f"Show - S01E{n:02}.de.srt" for n in range(51)]
    for path in paths:
        path.write_text(path.name)
    batch = TrashBatch(temp_dir)
    for path in paths:
        assert batch.move(str(path)) is None
    # No close(): that is where the process died.
    (listed,) = _batches(client)
    assert listed["file_count"] == 51
    assert _restore(client, listed["batch_id"]) == {"restored": 51, "failed": 0}
    assert all(p.read_text() == p.name for p in paths)


def test_a_partial_restore_lists_only_the_rest_with_its_old_date(client, pair):
    first, second = pair
    batch_id = _trash(client, first, second)
    (before,) = _batches(client)
    second.write_text("newer")

    assert _restore(client, batch_id) == {"restored": 1, "failed": 1}

    (rest,) = _batches(client)
    assert rest["files"] == [str(second)]
    assert rest["expires_at"] == before["expires_at"]
    second.unlink()
    assert _restore(client, batch_id) == {"restored": 1, "failed": 0}
    assert _batches(client) == []


def test_a_restored_subtitle_never_takes_over_foreign_quality_data(client, pair):
    path = pair[0]
    batch_id = _trash(client, path)
    quality = Path(f"{path}.quality.json")
    quality.write_text("[0.1234]")

    _restore(client, batch_id)

    assert not (path.exists() and quality.exists())
    assert quality.read_text() == "[0.1234]"
    quality.unlink()
    assert _restore(client, batch_id)["restored"] == 1


def test_batches_of_older_versions_stay_restorable(client, pair, temp_dir):
    batch_id = _trash(client, *pair)
    manifest = Path(temp_dir) / ".sublarr_trash" / batch_id / "manifest.json"
    data = json.loads(manifest.read_text())
    for entry in data["files"]:
        del entry["sha256"]
    manifest.write_text(json.dumps(data))

    assert _batches(client)[0]["file_count"] == 2
    assert _restore(client, batch_id) == {"restored": 2, "failed": 0}


@pytest.mark.parametrize(
    ("name", "language"),
    [
        ("Show.S01E01.de.hi.srt", "de"),
        ("Show.S01E01.de.sdh.srt", "de"),
        ("Show.S01E01.de.forced.srt", "de"),
        ("Show.S01E01.pt-BR.srt", "pt-br"),
        ("Show.S01E01.zh-Hant.srt", "zh-hant"),
        ("Show.S01E01.es-419.srt", "es-419"),
        ("Show.S01E01.srt", ""),
    ],
)
def test_the_trash_shows_the_language_of_every_variant(name, language):
    assert derive_language([{"original": f"/media/{name}"}]) == language
