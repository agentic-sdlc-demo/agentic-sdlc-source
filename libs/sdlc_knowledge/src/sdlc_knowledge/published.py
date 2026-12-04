"""Published knowledge stores in the knowledge bucket (Knowledge Store; DEC-0026).

    stores/<id>/manifest.json, chunks.jsonl, ...   one store, written once and never changed
    current.json                                   names the store in use; publishing rewrites only this object

An ingest run writes its store to a local folder, uploads it as a new `stores/<id>/` (the manifest last) and only
then points `current.json` at it, so a reader never sees a store that is still being written and a failed run
changes nothing. Knowledge Search reads `current.json`, downloads the store it names and checks again from time to
time. A location is a local folder (tests) or `gs://<knowledge bucket>[/prefix]`, used with the caller's own
credentials (Application Default Credentials)."""

import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sdlc_knowledge.records import CHUNKS, EDGES, ENTITIES, MANIFEST

CURRENT = "current.json"
STORES = "stores"
SEARCH_FILES = (CHUNKS, ENTITIES, EDGES, MANIFEST)  # what Knowledge Search reads
KEEP = 3  # stores kept after a publish: the new one, the previous one and one before it


class Location(Protocol):
    def read_current(self) -> tuple[bytes, str] | None:
        """The content of current.json and a stamp that changes whenever it is rewritten; None if absent."""
        ...

    def write_current(self, data: bytes) -> None: ...

    def upload(self, name: str, path: Path) -> None: ...

    def download(self, name: str, path: Path) -> bool:
        """False when the object does not exist."""
        ...

    def store_ids(self) -> list[str]: ...

    def delete_store(self, store_id: str) -> None: ...

    def describe(self) -> str: ...


class FolderLocation:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def read_current(self) -> tuple[bytes, str] | None:
        path = self.root / CURRENT
        if not path.is_file():
            return None
        stat = path.stat()
        return path.read_bytes(), f"{stat.st_mtime_ns}-{stat.st_size}"

    def write_current(self, data: bytes) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / f".{CURRENT}.tmp"
        tmp.write_bytes(data)
        tmp.replace(self.root / CURRENT)

    def upload(self, name: str, path: Path) -> None:
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)

    def download(self, name: str, path: Path) -> bool:
        source = self.root / name
        if not source.is_file():
            return False
        shutil.copyfile(source, path)
        return True

    def store_ids(self) -> list[str]:
        folder = self.root / STORES
        return sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []

    def delete_store(self, store_id: str) -> None:
        shutil.rmtree(self.root / STORES / store_id, ignore_errors=True)

    def describe(self) -> str:
        return str(self.root)


class GcsLocation:
    """The stamp of current.json is its object generation."""

    def __init__(self, bucket: str, prefix: str = "", client=None) -> None:
        if client is None:
            from google.cloud import storage

            client = storage.Client()
        self._client = client
        self._bucket = client.bucket(bucket)
        self.bucket_name = bucket
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    def read_current(self) -> tuple[bytes, str] | None:
        blob = self._bucket.get_blob(self.prefix + CURRENT)
        if blob is None:
            return None
        return blob.download_as_bytes(if_generation_match=blob.generation), str(blob.generation)

    def write_current(self, data: bytes) -> None:
        self._bucket.blob(self.prefix + CURRENT).upload_from_string(data, content_type="application/json")

    def upload(self, name: str, path: Path) -> None:
        self._bucket.blob(self.prefix + name).upload_from_filename(str(path))

    def download(self, name: str, path: Path) -> bool:
        blob = self._bucket.get_blob(self.prefix + name)
        if blob is None:
            return False
        blob.download_to_filename(str(path))
        return True

    def store_ids(self) -> list[str]:
        pages = self._client.list_blobs(self.bucket_name, prefix=f"{self.prefix}{STORES}/", delimiter="/").pages
        found: set[str] = set()
        for page in pages:
            found.update(p.rstrip("/").rpartition("/")[2] for p in page.prefixes)
        return sorted(found)

    def delete_store(self, store_id: str) -> None:
        for blob in self._client.list_blobs(self.bucket_name, prefix=f"{self.prefix}{STORES}/{store_id}/"):
            blob.delete()

    def describe(self) -> str:
        return f"gs://{self.bucket_name}/{self.prefix}"


def location_from_url(url: str) -> Location:
    """`gs://bucket[/prefix]` or a folder path."""
    if url.startswith("gs://"):
        bucket, _, prefix = url.removeprefix("gs://").partition("/")
        return GcsLocation(bucket, prefix)
    return FolderLocation(Path(url))


def current(location: Location) -> tuple[dict[str, Any], str] | None:
    """The pointer to the store in use and its stamp; None before the first publish."""
    found = location.read_current()
    if found is None:
        return None
    raw, stamp = found
    try:
        pointer = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"{CURRENT} is not JSON: {exc}") from exc
    store_id = pointer.get("store") if isinstance(pointer, dict) else None
    if not isinstance(store_id, str) or not store_id or "/" in store_id or store_id.startswith("."):
        raise ValueError(f"{CURRENT} names an invalid store {store_id!r}")
    return pointer, stamp


def fetch(location: Location, store_id: str, into: Path, names: tuple[str, ...] = SEARCH_FILES) -> list[str]:
    """Download the named files of one store into a folder; returns those that exist. The manifest is required."""
    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    found = [n for n in names if location.download(f"{STORES}/{store_id}/{n}", into / n)]
    if MANIFEST not in found:
        raise FileNotFoundError(f"{location.describe()}{STORES}/{store_id}/{MANIFEST}")
    return found


def publish(location: Location, directory: Path, run_id: str, now: datetime | None = None, keep: int = KEEP) -> str:
    """Upload every file of a written store as a new store, the manifest last, then point current.json at it and
    remove older stores beyond `keep` (never the new one or the one it replaces). Returns the new store's ID."""
    directory = Path(directory)
    files = sorted(p for p in directory.iterdir() if p.is_file() and not p.name.endswith(".tmp"))
    if not any(p.name == MANIFEST for p in files):
        raise FileNotFoundError(f"{directory / MANIFEST}")
    now = now or datetime.now(UTC)
    store_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    for path in sorted(files, key=lambda p: p.name == MANIFEST):
        location.upload(f"{STORES}/{store_id}/{path.name}", path)
    before = current(location)
    previous = before[0]["store"] if before else None
    pointer = {"store": store_id, "published_at": now.isoformat(), "run_id": run_id, "previous": previous}
    location.write_current(json.dumps(pointer, indent=2).encode())
    protected = {s for s in (store_id, previous) if s}
    older = [s for s in location.store_ids() if s not in protected]  # oldest first: IDs start with their time
    spare = max(0, keep - len(protected))  # older stores kept besides the new and the previous one
    for store in older[: len(older) - spare]:
        location.delete_store(store)
    return store_id
