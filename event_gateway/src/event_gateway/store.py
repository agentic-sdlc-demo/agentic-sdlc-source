"""Deliveries and runs, under `events/` of a bucket (DEC-0003): one object per delivery, created only if absent, so a
redelivered event starts at most one run (FR-TRIG-001); and one object per run with its session, so a retried task
continues the same run. Deleted after 7 days by the bucket's lifecycle. The store itself is sdlc_service.objects."""

from pathlib import Path

import httpx
from sdlc_service.objects import DirObjects, GcsObjects, JsonObjects

PREFIX = "events"
EventStore = JsonObjects


class DirStore(DirObjects):
    """A folder, for the local environment and tests."""

    def __init__(self, root: Path) -> None:
        super().__init__(root, PREFIX)


class GcsStore(GcsObjects):
    """Objects under `events/` of a bucket."""

    def __init__(self, bucket: str, client: httpx.AsyncClient | None = None, credentials=None) -> None:
        super().__init__(bucket, PREFIX, client, credentials)
