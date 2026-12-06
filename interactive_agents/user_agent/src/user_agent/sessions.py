"""user_agent's session store on Agent Runtime: ADK's VertexAiSessionService, listing a user's chats newest first.

ADK lists sessions without an order, which Agent Runtime answers by creation time; it asks explicitly for
`create_time desc`, as Google's documentation advises over `update_time desc` (which can answer 503). sdlc_ui sorts
the chats by their last update itself. Every page is read, as ADK does."""

import json
import os
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from google.adk.sessions import InMemorySessionService, Session
from google.adk.sessions.base_session_service import BaseSessionService, ListSessionsResponse
from google.adk.sessions.vertex_ai_session_service import VertexAiSessionService

ORDER_BY = "create_time desc"
PAGE_SIZE = 100
MAX_PAGES = 50  # 5,000 chats: a bound, not a limit anyone reaches


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _timestamp(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def list_path(engine_id: str, user_id: str | None, page_token: str = "") -> str:
    """The relative path of one page of `sessions.list`, ordered by creation time, newest first."""
    query: dict[str, Any] = {"orderBy": ORDER_BY, "pageSize": PAGE_SIZE}
    if user_id is not None:
        query["filter"] = f"user_id={_quote(user_id)}"
    if page_token:
        query["pageToken"] = page_token
    return f"reasoningEngines/{engine_id}/sessions?{urlencode(query)}"


def _requester(api_client: Any) -> Any:
    """The object that sends a raw request: the agentplatform AsyncClient's BaseApiClient (`_api_client`), which the
    SDK's typed sessions.list uses too; the client itself if it has `async_request` (a google.genai client)."""
    inner = getattr(api_client, "_api_client", None)
    if inner is not None and hasattr(inner, "async_request"):
        return inner
    if hasattr(api_client, "async_request"):
        return api_client
    raise TypeError(f"{type(api_client).__name__} offers no raw request to list sessions in order")


class OrderedSessionService(VertexAiSessionService):
    """VertexAiSessionService whose list names its order (`create_time desc`) and keeps it."""

    async def list_sessions(self, *, app_name: str, user_id: str | None = None) -> ListSessionsResponse:
        engine_id = self._get_reasoning_engine_id(app_name)
        requester = _requester(self._get_api_client())
        sessions: list[Session] = []
        token = ""
        for _ in range(MAX_PAGES):
            response = await requester.async_request("get", list_path(engine_id, user_id, token), {}, None)
            body = json.loads(response.body) if response.body else {}
            for item in body.get("sessions") or ():
                sessions.append(
                    Session(
                        app_name=app_name,
                        user_id=str(item.get("userId") or ""),
                        id=str(item.get("name") or "").rsplit("/", 1)[-1],
                        state=item.get("sessionState") or {},
                        last_update_time=_timestamp(item.get("updateTime")),
                    )
                )
            token = str(body.get("nextPageToken") or "")
            if not token:
                break
        return ListSessionsResponse(sessions=sessions)


def session_service() -> BaseSessionService:
    """AdkApp's session_service_builder: the ordered Vertex AI store on Agent Runtime, in memory elsewhere."""
    engine_id = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID")
    if not engine_id:
        return InMemorySessionService()
    return OrderedSessionService(
        project=os.environ.get("GOOGLE_CLOUD_PROJECT"),
        location=os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION") or os.environ.get("GOOGLE_CLOUD_LOCATION"),
        agent_engine_id=engine_id,
    )
