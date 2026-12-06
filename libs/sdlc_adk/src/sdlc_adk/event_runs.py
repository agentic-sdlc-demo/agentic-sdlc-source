"""What the event agents share (DEC-0007, DEC-0015, DEC-0030): who they call event_agent_mcp as, and the Agent Runtime
application that serves only the event gateway's runs. ci_workflow_agent and operations_agent each run on their own
engine with this code; only they import this module (it needs Vertex AI's agent_engines).

The run is the session: the event gateway creates it with the team, subscription, run ID, workflow, event and inputs
in its state, and nothing else writes them. Every call to event_agent_mcp carries them as headers, with the runtime's
own service account's Google ID token as proof (the system identity). A session without them is sent without them,
and event_agent_mcp refuses it (fail closed).
"""

import os
from collections.abc import Callable, Mapping
from typing import Any

from vertexai.agent_engines import AdkApp

from sdlc_adk import IdTokens

SYSTEM_USER = "system"
SURFACE = "event_agents"
TEAM, SUBSCRIPTION, RUN, EVENT, INPUTS, WORKFLOW = (
    "sdlc_team",
    "sdlc_subscription",
    "sdlc_run_id",
    "sdlc_event",
    "sdlc_inputs",
    "sdlc_workflow",
)
STATE_KEYS = (TEAM, SUBSCRIPTION, RUN, EVENT, INPUTS, WORKFLOW)
REQUIRED = (TEAM, SUBSCRIPTION, RUN, WORKFLOW)
EVENT_HEADERS = {
    "event_source": "X-SDLC-Event-Source",
    "event_type": "X-SDLC-Event-Type",
    "delivery_id": "X-SDLC-Event-Delivery",
    "subject": "X-SDLC-Event-Subject",
}


def mcp_headers(state: Mapping[str, Any], tokens: IdTokens | None) -> dict[str, str]:
    """The headers of one call to event_agent_mcp; none at all without a run."""
    run = {name: state.get(key) for name, key in (("team", TEAM), ("sub", SUBSCRIPTION), ("run", RUN))}
    if not all(isinstance(v, str) and v for v in run.values()):
        return {}
    headers = {"X-SDLC-Team": run["team"], "X-SDLC-Subscription": run["sub"], "X-SDLC-Run-Id": run["run"]}
    event = state.get(EVENT) or {}
    headers |= {h: str(event[k]) for k, h in EVENT_HEADERS.items() if isinstance(event, dict) and event.get(k)}
    if tokens is not None:
        headers["Authorization"] = f"Bearer {tokens.get()}"
    else:
        headers["X-SDLC-Surface"] = SURFACE  # local only: event_agent_mcp accepts it in mode trusted_header
    return headers


def header_provider(tokens: IdTokens | None) -> Callable[[Any], dict[str, str]]:
    def provide(ctx) -> dict[str, str]:
        return mcp_headers(ctx.state, tokens)

    return provide


def tokens_from_env(mcp_url: str, environ: Mapping[str, str] | None = None) -> IdTokens | None:
    """`SDLC_CALLER_AUTH=id_token` (default) proves the runtime with its ID token; `none` only against a local
    event_agent_mcp."""
    e = os.environ if environ is None else environ
    auth = e.get("SDLC_CALLER_AUTH", "id_token")
    if auth == "none":
        return None
    if auth != "id_token":
        raise ValueError("SDLC_CALLER_AUTH must be id_token or none")
    return IdTokens(e.get("SDLC_MCP_AUDIENCE") or mcp_url.removesuffix("/mcp"))


class Refused(ValueError):
    """A request the application does not serve; the message says why, never echoing argument values."""


class EventRunApp(AdkApp):
    """Only the event gateway calls it, with its own service account: it creates one session per run with the run in
    the session's state, then streams the event into it. Every session belongs to the one user `system`; the state
    may hold only the run's keys, so nothing else can steer what the run does or which headers it sends."""

    def register_operations(self) -> dict[str, list[str]]:
        return {"async": ["async_create_session", "async_get_session"], "async_stream": ["async_stream_query"]}

    async def async_create_session(self, *, user_id: str, state: dict[str, Any] | None = None, **kwargs):
        state = dict(state or {})
        if user_id != SYSTEM_USER:
            raise Refused(f"runs belong to the user {SYSTEM_USER}")
        if set(state) - set(STATE_KEYS):
            raise Refused(f"state may hold only {', '.join(STATE_KEYS)}")
        if not all(isinstance(state.get(k), str) and state[k] for k in REQUIRED):
            raise Refused(f"a run needs {', '.join(REQUIRED)}")
        return await super().async_create_session(user_id=user_id, state=state)

    async def async_get_session(self, *, user_id: str, session_id: str, **kwargs):
        return await super().async_get_session(user_id=user_id, session_id=session_id)

    async def async_stream_query(self, *, message, user_id: str, session_id: str | None = None, **kwargs):
        if user_id != SYSTEM_USER or not session_id:
            raise Refused("a query needs the session_id of a run")
        if kwargs.get("session_events"):
            raise Refused("session events cannot be supplied")
        await super().async_get_session(user_id=user_id, session_id=session_id)
        async for event in super().async_stream_query(message=message, user_id=user_id, session_id=session_id):
            yield event


def resumable_app(name: str, root) -> Any:
    """An ADK App that is resumable, so a retried task continues the run from where it stopped."""
    from google.adk.apps import App, ResumabilityConfig

    return App(name=name, root_agent=root, resumability_config=ResumabilityConfig(is_resumable=True))
