"""Small JSON records in the artifact bucket, under one prefix per component (DEC-0003): the event gateway's
deliveries and runs under `events/`, the A2A router's tasks and conversations under `a2a/`. A folder stands in for
the bucket in the local environment and in tests. The bucket's lifecycle deletes them."""

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

NAME = re.compile(r"^[A-Za-z0-9._/-]{1,400}$")
PREFIX = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
STORAGE = "https://storage.googleapis.com"


def check_name(name: str) -> str:
    if not NAME.match(name) or ".." in name.split("/"):
        raise ValueError(f"not an object name: {name!r}")
    return name


class JsonObjects(Protocol):
    async def claim(self, name: str, value: dict[str, Any]) -> bool: ...
    async def read(self, name: str) -> dict[str, Any] | None: ...
    async def write(self, name: str, value: dict[str, Any]) -> None: ...
    async def delete(self, name: str) -> None: ...
    async def names(self, prefix: str) -> list[str]: ...


class DirObjects:
    """A folder, for the local environment and tests: `<root>/<prefix>/<name>`."""

    def __init__(self, root: Path, prefix: str) -> None:
        if not PREFIX.match(prefix):
            raise ValueError(f"not a prefix: {prefix!r}")
        self.root, self.prefix = root, prefix

    def _path(self, name: str) -> Path:
        path = self.root / self.prefix / check_name(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    async def claim(self, name: str, value: dict[str, Any]) -> bool:
        try:
            fd = os.open(self._path(name), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f)
        return True

    async def read(self, name: str) -> dict[str, Any] | None:
        path = self._path(name)
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    async def write(self, name: str, value: dict[str, Any]) -> None:
        self._path(name).write_text(json.dumps(value), encoding="utf-8")

    async def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)

    async def names(self, prefix: str) -> list[str]:
        """The names under `prefix` (a folder of names)."""
        folder = self.root / self.prefix / check_name(prefix.rstrip("/"))
        if not folder.is_dir():
            return []
        base = self.root / self.prefix
        return sorted(p.relative_to(base).as_posix() for p in folder.rglob("*") if p.is_file())


class GcsObjects:
    """Objects under `<prefix>/` of a bucket, through the Cloud Storage JSON API with the service's own identity."""

    def __init__(self, bucket: str, prefix: str, client: httpx.AsyncClient | None = None, credentials=None) -> None:
        if not PREFIX.match(prefix):
            raise ValueError(f"not a prefix: {prefix!r}")
        self.bucket, self.prefix = bucket, prefix
        self.client = client or httpx.AsyncClient(timeout=15)
        self._credentials = credentials

    async def _headers(self) -> dict[str, str]:
        if self._credentials is None:
            import google.auth

            self._credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/devstorage.read_write"])
        if not self._credentials.valid:
            import google.auth.transport.requests

            await asyncio.to_thread(self._credentials.refresh, google.auth.transport.requests.Request())
        return {"Authorization": f"Bearer {self._credentials.token}"}

    def _object(self, name: str) -> str:
        return f"{self.prefix}/{check_name(name)}"

    async def _upload(self, name: str, value: dict[str, Any], only_if_absent: bool) -> bool:
        params = {"uploadType": "media", "name": self._object(name)}
        if only_if_absent:
            params["ifGenerationMatch"] = "0"
        response = await self.client.post(
            f"{STORAGE}/upload/storage/v1/b/{self.bucket}/o",
            params=params,
            content=json.dumps(value).encode(),
            headers={**await self._headers(), "Content-Type": "application/json"},
        )
        if only_if_absent and response.status_code == 412:  # the object exists: claimed before
            return False
        response.raise_for_status()
        return True

    async def claim(self, name: str, value: dict[str, Any]) -> bool:
        return await self._upload(name, value, only_if_absent=True)

    async def read(self, name: str) -> dict[str, Any] | None:
        response = await self.client.get(
            f"{STORAGE}/storage/v1/b/{self.bucket}/o/{quote(self._object(name), safe='')}",
            params={"alt": "media"},
            headers=await self._headers(),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def write(self, name: str, value: dict[str, Any]) -> None:
        await self._upload(name, value, only_if_absent=False)

    async def names(self, prefix: str) -> list[str]:
        """The names under `prefix`, at most 1,000."""
        response = await self.client.get(
            f"{STORAGE}/storage/v1/b/{self.bucket}/o",
            params={"prefix": f"{self.prefix}/{check_name(prefix.rstrip('/'))}/", "fields": "items(name)"},
            headers=await self._headers(),
        )
        response.raise_for_status()
        cut = len(self.prefix) + 1
        return sorted(item["name"][cut:] for item in (response.json() or {}).get("items") or [])

    async def delete(self, name: str) -> None:
        response = await self.client.delete(
            f"{STORAGE}/storage/v1/b/{self.bucket}/o/{quote(self._object(name), safe='')}",
            headers=await self._headers(),
        )
        if response.status_code != 404:
            response.raise_for_status()
