import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from sdlc_adk import A2AClient, IdTokens, McpCaller, StepError, skills_dir, task_summary


def test_id_tokens_are_fetched_once_and_cached():
    calls = []
    tokens = IdTokens("https://mcp.example.test", fetch=lambda aud: calls.append(aud) or f"token-for-{aud}")
    assert tokens.get() == tokens.get() == "token-for-https://mcp.example.test"
    assert calls == ["https://mcp.example.test"]


def test_the_caller_sends_the_steps_headers_and_maps_refusals():
    seen = []

    def server(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = json.loads(request.content)["params"]["name"]
        if name == "denied":
            return httpx.Response(403, json={"error": "forbidden", "error_description": "not_a_system_team"})
        if name == "refused":
            text = json.dumps({"error": "not_approved", "message": "design.md is not approved"})
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": [{"text": text}], "isError": True}}
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='data: {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"text": "{\\"ok\\": true}"}]}}\n',
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(server))
    caller = McpCaller("https://mcp/mcp", lambda ctx: {"X-SDLC-Team": ctx.state["team"]}, client=client)
    ctx = SimpleNamespace(state={"team": "payments"})
    assert asyncio.run(caller.call(ctx, "feature_status", {"control_id": "F-1"})) == {"ok": True}
    assert seen[0].headers["x-sdlc-team"] == "payments" and seen[0].headers["mcp-name"] == "feature_status"
    for name, code in (("denied", "forbidden"), ("refused", "not_approved")):
        with pytest.raises(StepError) as exc:
            asyncio.run(caller.call(ctx, name))
        assert exc.value.code == code


def test_the_first_existing_skills_folder_is_used(tmp_path):
    assert skills_dir([None, tmp_path / "missing", tmp_path]) == tmp_path
    with pytest.raises(FileNotFoundError):
        skills_dir([None, tmp_path / "missing"])


def test_the_a2a_client_requests_a_run_and_follows_its_task():
    seen = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        if request.headers.get("x-sdlc-user-id") == "nobody":
            return httpx.Response(403, json={"error": "forbidden"})
        if body["method"] == "SendMessage":
            task = {"id": "t-1", "status": {"state": "TASK_STATE_WORKING"}}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"task": task}})
        artifact = {"artifactId": "a", "parts": [{"data": {"status": "done", "review": "https://r"}}]}
        task = {
            "id": "t-1",
            "status": {"state": "TASK_STATE_COMPLETED", "message": {"parts": [{"text": "1 run(s) done"}]}},
        }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {**task, "artifacts": [artifact]}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(gateway))
    ctx = SimpleNamespace(user="u1")
    a2a = A2AClient("https://gw/a2a", lambda c: {"X-SDLC-User-Id": c.user}, client=client)
    task = asyncio.run(a2a.send(ctx, {"skill": "review", "repository": "o/r", "number": 3}, "m-1"))
    sent = json.loads(seen[0].content)
    assert seen[0].url == "https://gw/a2a/" and seen[0].headers["a2a-version"] == "1.0"
    assert sent["params"]["message"]["parts"] == [{"data": {"skill": "review", "repository": "o/r", "number": 3}}]
    assert task_summary(task)["state"] == "working"
    done = task_summary(asyncio.run(a2a.get(ctx, "t-1")))
    assert done == {
        "task_id": "t-1",
        "state": "completed",
        "message": "1 run(s) done",
        "runs": [{"status": "done", "review": "https://r"}],
    }
    with pytest.raises(StepError) as exc:
        asyncio.run(a2a.get(SimpleNamespace(user="nobody"), "t-1"))
    assert exc.value.code == "forbidden"
