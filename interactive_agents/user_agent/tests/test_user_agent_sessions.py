"""user_agent lists a user's chats in a named order, create_time desc, reading every page."""

import asyncio
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from google.adk.sessions import InMemorySessionService
from user_agent.sessions import ORDER_BY, OrderedSessionService, list_path, session_service


def test_the_list_names_its_order_and_quotes_the_user():
    query = parse_qs(urlsplit(list_path("123", 'ada"x', "tok")).query)
    assert query == {"orderBy": ["create_time desc"], "pageSize": ["100"], "filter": ['user_id="ada\\"x"'],
                     "pageToken": ["tok"]}  # fmt: skip
    assert ORDER_BY == "create_time desc"


def test_every_page_is_read_in_the_order_agent_runtime_returns(monkeypatch):
    pages = {
        "": {
            "sessions": [
                {
                    "name": "x/sessions/3",
                    "userId": "ada",
                    "updateTime": "2026-12-06T07:28:59Z",
                    "sessionState": {"t": "c"},
                }
            ],
            "nextPageToken": "p2",
        },  # fmt: skip
        "p2": {"sessions": [{"name": "x/sessions/1", "userId": "ada", "updateTime": "2026-12-06T07:30:22Z"}]},
    }
    paths = []

    class Requester:  # google.genai's BaseApiClient
        async def async_request(self, method, path, body, options):
            paths.append(path)
            token = parse_qs(urlsplit(path).query).get("pageToken", [""])[0]
            return SimpleNamespace(body=json.dumps(pages[token]))

    service = OrderedSessionService(project="p", location="europe-west3", agent_engine_id="123")
    # The client ADK builds (agentplatform's AsyncClient) sends raw requests through its `_api_client`.
    client = service._build_api_client()
    assert hasattr(client._api_client, "async_request")
    monkeypatch.setattr(client, "_api_client", Requester())
    monkeypatch.setattr(service, "_get_api_client", lambda: client)
    listed = asyncio.run(service.list_sessions(app_name="123", user_id="ada")).sessions
    assert [s.id for s in listed] == ["3", "1"] and listed[0].state == {"t": "c"}  # as returned, not re-sorted
    assert all("orderBy=create_time+desc" in p and p.startswith("reasoningEngines/123/sessions?") for p in paths)
    assert len(paths) == 2


def test_outside_agent_runtime_the_sessions_stay_in_memory(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", raising=False)
    assert isinstance(session_service(), InMemorySessionService)
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "123")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "p")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "europe-west3")
    assert isinstance(session_service(), OrderedSessionService)
