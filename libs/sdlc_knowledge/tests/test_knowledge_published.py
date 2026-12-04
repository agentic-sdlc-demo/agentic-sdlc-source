import json
from datetime import UTC, datetime, timedelta

import pytest
from sdlc_knowledge import Chunk, Store, read_store, write_store
from sdlc_knowledge.published import CURRENT, STORES, FolderLocation, current, fetch, publish


def _store(tmp_path, name: str, text: str):
    folder = tmp_path / name
    chunk = Chunk("c1", "docs", "internal", "a.md", "", 1, 1, "", text, "h", (0.1,), ("source:docs",))
    write_store(folder, Store({"sources": {}}, [chunk]))
    (folder / "extractions.jsonl").write_text("", encoding="utf-8")  # ingest's own cache travels with the store
    return folder


def test_nothing_is_current_before_the_first_publish(tmp_path):
    assert current(FolderLocation(tmp_path / "bucket")) is None


def test_publish_then_fetch_reads_the_same_store(tmp_path):
    bucket = FolderLocation(tmp_path / "bucket")
    store_id = publish(bucket, _store(tmp_path, "one", "first"), "run-1")
    pointer, _ = current(bucket)
    assert pointer["store"] == store_id and pointer["previous"] is None and pointer["run_id"] == "run-1"
    found = fetch(bucket, store_id, tmp_path / "read")
    assert "extractions.jsonl" not in found  # search reads only its four files
    assert read_store(tmp_path / "read").chunks[0].text == "first"
    assert "extractions.jsonl" in fetch(bucket, store_id, tmp_path / "all", ("manifest.json", "extractions.jsonl"))


def test_a_new_publish_points_back_and_changes_the_stamp(tmp_path):
    bucket = FolderLocation(tmp_path / "bucket")
    first = publish(bucket, _store(tmp_path, "one", "first"), "run-1")
    _, stamp = current(bucket)
    second = publish(bucket, _store(tmp_path, "two", "second"), "run-2", now=datetime.now(UTC) + timedelta(seconds=5))
    pointer, new_stamp = current(bucket)
    assert pointer == {**pointer, "store": second, "previous": first} and new_stamp != stamp


def test_older_stores_are_pruned_but_never_the_current_or_previous(tmp_path):
    bucket = FolderLocation(tmp_path / "bucket")
    start = datetime(2026, 12, 1, tzinfo=UTC)
    ids = [
        publish(bucket, _store(tmp_path, f"s{i}", str(i)), f"run-{i}", now=start + timedelta(hours=i), keep=3)
        for i in range(5)
    ]
    assert bucket.store_ids() == ids[-3:]
    assert current(bucket)[0]["previous"] == ids[-2]


def test_a_store_without_a_manifest_is_never_published(tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    with pytest.raises(FileNotFoundError):
        publish(FolderLocation(tmp_path / "bucket"), folder, "run")
    assert not (tmp_path / "bucket" / CURRENT).exists()


@pytest.mark.parametrize("store", ["", "../x", "a/b", ".hidden", 3])
def test_a_pointer_to_an_invalid_store_is_refused(tmp_path, store):
    (tmp_path / CURRENT).write_text(json.dumps({"store": store}), encoding="utf-8")
    with pytest.raises(ValueError):
        current(FolderLocation(tmp_path))


def test_fetching_a_missing_store_fails(tmp_path):
    (tmp_path / STORES).mkdir()
    with pytest.raises(FileNotFoundError):
        fetch(FolderLocation(tmp_path), "nope", tmp_path / "into")
