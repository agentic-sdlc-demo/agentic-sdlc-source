"""user_agent on Agent Runtime, called with the router's own service account for one verified user (DEC-0010,
DEC-0017): sessions are created with the user's ID, email and A2A surface in their state, and every query names the
user, so another user's session is never found."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

EMAIL_KEY, SURFACE_KEY = "sdlc_user_email", "sdlc_surface"
REQUEST_INPUT = "adk_request_input"
ROOT_AGENT = "user_agent"


class EngineError(Exception):
    """The agent runtime refused or failed; never carries its body, which could quote the request."""


class Credentials:
    """Google access tokens of the router's own identity, refreshed when needed."""

    def __init__(self, credentials=None) -> None:
        self._credentials = credentials

    async def token(self) -> str:
        if self._credentials is None:
            import google.auth

            self._credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not self._credentials.valid:
            import google.auth.transport.requests

            await asyncio.to_thread(self._credentials.refresh, google.auth.transport.requests.Request())
        return self._credentials.token


class Engine:
    def __init__(self, url: str, credentials: Credentials | None, client: httpx.AsyncClient | None = None) -> None:
        self.url, self.credentials = url, credentials
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, read=1800))

    async def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.credentials is not None:
            headers["Authorization"] = f"Bearer {await self.credentials.token()}"
        return headers

    async def query(self, method: str, payload: dict[str, Any]) -> Any:
        response = await self.client.post(
            f"{self.url}:query", json={"class_method": method, "input": payload}, headers=await self._headers()
        )
        if response.status_code >= 400:
            raise EngineError(f"agent {method} HTTP {response.status_code}")
        return response.json().get("output")

    async def create_session(self, user_id: str, email: str, surface: str) -> str:
        state = {EMAIL_KEY: email, SURFACE_KEY: surface}
        created = await self.query("async_create_session", {"user_id": user_id, "state": state})
        session_id = str((created or {}).get("id") or "")
        if not session_id:
            raise EngineError("the agent runtime returned no session")
        return session_id

    async def get_session(self, user_id: str, session_id: str) -> dict[str, Any] | None:
        try:
            return await self.query("async_get_session", {"user_id": user_id, "session_id": session_id})
        except EngineError:
            return None  # not this user's, or gone

    async def stream(self, user_id: str, session_id: str, message: Any) -> AsyncIterator[dict[str, Any]]:
        payload = {"user_id": user_id, "session_id": session_id, "message": message}
        async with self.client.stream(
            "POST",
            f"{self.url}:streamQuery?alt=sse",
            json={"class_method": "async_stream_query", "input": payload},
            headers=await self._headers(),
        ) as response:
            if response.status_code >= 400:
                raise EngineError(f"agent stream HTTP {response.status_code}")
            async for line in response.aiter_lines():
                text = line.strip().removeprefix("data:").strip()
                if not text or text.startswith(":"):
                    continue
                try:
                    item = json.loads(text)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    yield item


def _parts(event: dict[str, Any]) -> list[dict[str, Any]]:
    return list(((event.get("content") or {}).get("parts")) or [])


def _call(part: dict[str, Any]) -> dict[str, Any] | None:
    return part.get("function_call") or part.get("functionCall")


def _result(part: dict[str, Any]) -> dict[str, Any] | None:
    return part.get("function_response") or part.get("functionResponse")


def pending_question(session: dict[str, Any] | None) -> dict[str, Any] | None:
    """The workflow question the session is waiting on: the last `adk_request_input` call without an answer."""
    asked: dict[str, dict[str, Any]] = {}
    for event in (session or {}).get("events") or []:
        for part in _parts(event):
            call, result = _call(part), _result(part)
            if call and call.get("name") == REQUEST_INPUT and call.get("id"):
                asked[call["id"]] = call
            if result and result.get("id") in asked:
                asked.pop(result["id"])
    return list(asked.values())[-1] if asked else None


def answer(call_id: str, text: str) -> dict[str, Any]:
    """The user's reply as the function response that resumes the workflow (as sdlc_ui sends it)."""
    try:
        value: Any = json.loads(text)
    except ValueError:
        value = text
    response = {"id": call_id, "name": REQUEST_INPUT, "response": {"result": value}}
    return {"role": "user", "parts": [{"function_response": response}]}


def visible_text(event: dict[str, Any]) -> str:
    """The root agent's own words in one event (a workflow's inner agents and steps are not the conversation)."""
    if event.get("partial") or event.get("author") not in (None, ROOT_AGENT):
        return ""
    return "".join(p["text"] for p in _parts(event) if isinstance(p.get("text"), str) and not p.get("thought"))


def questions(event: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for p in _parts(event) if (c := _call(p)) and c.get("name") == REQUEST_INPUT]


def tool_calls(event: dict[str, Any]) -> list[str]:
    """The root agent's tool and workflow calls, by name, for status updates."""
    if event.get("author") not in (None, ROOT_AGENT):
        return []
    return [c.get("name", "") for p in _parts(event) if (c := _call(p)) and c.get("name") != REQUEST_INPUT]


def is_error(event: dict[str, Any]) -> bool:
    return bool(event.get("error_code") or event.get("errorCode") or event.get("error"))
