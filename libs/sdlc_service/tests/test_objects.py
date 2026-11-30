"""The JSON records of a component (DEC-0003): claimed once, read, written, listed by prefix and deleted, in a folder
and in a bucket (faked)."""

import asyncio
import json

import httpx
from sdlc_service.objects import DirObjects, GcsObjects


def test_a_folder_claims_once_and_lists_a_prefix(tmp_path):
    objects = DirObjects(tmp_path, "events")
    assert asyncio.run(objects.claim("active/payments/r1.json", {"since": 1})) is True
    assert asyncio.run(objects.claim("active/payments/r1.json", {"since": 2})) is False
    asyncio.run(objects.write("active/payments/r2.json", {"since": 3}))
    asyncio.run(objects.write("active/risk/r3.json", {}))
    assert asyncio.run(objects.names("active/payments")) == ["active/payments/r1.json", "active/payments/r2.json"]
    asyncio.run(objects.delete("active/payments/r1.json"))
    assert asyncio.run(objects.names("active/payments")) == ["active/payments/r2.json"]
    assert asyncio.run(objects.names("active/none")) == []


def test_a_bucket_lists_a_prefix_under_the_components_own():
    seen = []

    def gcs(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": [{"name": "events/active/payments/r1.json"}]})

    creds = type("C", (), {"valid": True, "token": "t"})()
    objects = GcsObjects("bucket", "events", httpx.AsyncClient(transport=httpx.MockTransport(gcs)), creds)
    assert asyncio.run(objects.names("active/payments")) == ["active/payments/r1.json"]
    assert seen[0].url.params["prefix"] == "events/active/payments/" and json.dumps(dict(seen[0].url.params))
