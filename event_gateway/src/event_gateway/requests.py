"""Runs requested over A2A (DEC-0018, FR-TRIG-001): user_agent asks the gateway, for one of its users, to implement
a merged feature or to review a pull request.

- **Who.** A declared caller of a surface some subscription lists in `requesters`, proved by its Google ID token,
  forwarding the user (DEC-0010). The session's origin surface (`X-SDLC-Origin-Surface`) is audited, and refused when
  it is not a declared user surface. Anything else gets 401 or 403 before the SDK sees the request.
- **What.** The message's data part: `{"skill": "implement" | "review" | "confirm", "repository": "<owner>/<repo>",
  "number": <pull request>, "repo": "<target>", "feedback": "...", "revision": "<token>" (the last three
  implement only; `revision` asks for a revision that addresses the open review findings, DEC-0021)}`. The user must
  be a member of a team the system identity acts for whose repository it is. The gateway reads the pull request from
  GitHub itself: `implement` needs the feature's pull request merged, `review` an open one, `confirm` an incident or
  bug record's pull request merged on the control repository (DEC-0030); a merge by a system account approves
  neither.
- **Then, as a webhook.** The event is built from those facts and triaged; each matching subscription that lists the
  caller's surface becomes runs named by the facts (triage.run_name), so asking twice starts nothing new.
- **The task.** One A2A task per request, under `events/a2a/<user>/`, found only by its requester. Its state follows
  the runs' records: submitted, working, then completed when every run ended well, or failed with the reason. Each
  finished run adds an artifact with its result (the pull request, the review, the Jira task).
"""

import hashlib
import json
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from a2a.auth.user import User
from a2a.helpers import get_data_parts, new_data_artifact, new_task, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events import EventQueue
from a2a.server.routes import ServerCallContextBuilder
from a2a.server.tasks import TaskUpdater
from a2a.server.tasks.task_store import TaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    ListTasksRequest,
    ListTasksResponse,
    Task,
    TaskState,
)
from google.protobuf import json_format
from sdlc_config_store import ConfigStore, ConfigUnavailable
from sdlc_identity import GoogleTokens, Identity, IdentitySettings, Rejected, identify
from sdlc_logging import audit
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from event_gateway.runs import record_of
from event_gateway.store import EventStore

if TYPE_CHECKING:
    from event_gateway import Gateway

PATH = "/a2a"
ORIGIN_HEADER = "x-sdlc-origin-surface"
IDENTITY, ORIGIN = "sdlc.identity", "sdlc.origin"
SKILLS = {
    "implement": ("implement",),
    "review": ("security_review", "quality_review"),
    "confirm": ("incident_confirm",),  # DEC-0030
}
ACTIONS = {"implement": "closed", "review": "opened", "confirm": "closed"}
ID = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")
MAX_FEEDBACK = 4_000
DONE = {"done", "revised"}


class Refused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code, self.message = code, message


def requester_surfaces(config: Mapping[str, Any]) -> set[str]:
    return {s for sub in (config.get("subscriptions") or {}).values() for s in sub.get("requesters") or ()}


class Requester(User):
    """The user a request is for, and the surface their session came from; the owner of the request's tasks."""

    def __init__(self, identity: Identity, origin: str) -> None:
        self.identity, self.origin = identity, origin

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return self.identity.user_id


class RequireRequester:
    """ASGI middleware for `/a2a`: a declared requester forwarding a user; the agent card is public."""

    def __init__(self, app: ASGIApp, config: ConfigStore, tokens: GoogleTokens, env: str, audiences) -> None:
        self.app, self.config, self.tokens, self.env, self.audiences = app, config, tokens, env, audiences

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith(PATH) or path.startswith(f"{PATH}/.well-known/"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            await JSONResponse({"error": "unavailable"}, 503)(scope, receive, send)
            return
        try:
            identity = await identify(
                request.headers,
                IdentitySettings.from_config(bundle.config),
                self.tokens,
                env=self.env,
                audiences=self.audiences,
            )
        except Rejected as exc:
            audit("request.denied", reason=exc.reason)
            await JSONResponse({"error": "unauthorized"}, 401)(scope, receive, send)
            return
        surfaces = bundle.config.get("surfaces") or {}
        origin = (request.headers.get(ORIGIN_HEADER) or "").strip()
        fields = {"user_id": identity.user_id, "surface": identity.surface, "origin_surface": origin or None}
        if identity.surface not in requester_surfaces(bundle.config):
            audit("request.denied", reason="not_a_requester", **fields)
            await JSONResponse({"error": "forbidden"}, 403)(scope, receive, send)
            return
        if origin and (origin not in surfaces or (surfaces.get(origin) or {}).get("system")):
            audit("request.denied", reason="unknown_origin", **fields)
            await JSONResponse({"error": "forbidden"}, 403)(scope, receive, send)
            return
        scope[IDENTITY], scope[ORIGIN] = identity, origin or identity.surface
        await self.app(scope, receive, send)


class VerifiedRequester(ServerCallContextBuilder):
    def build(self, request: Request) -> ServerCallContext:
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("authorization", "cookie")}
        return ServerCallContext(
            user=Requester(request.scope[IDENTITY], request.scope[ORIGIN]), state={"headers": headers}
        )


def agent_card(public_url: str) -> AgentCard:
    url = f"{public_url}{PATH}/"
    skills = [
        AgentSkill(
            id="implement",
            name="Implement a merged feature",
            description="ci_workflow_agent implements each target repository's plan of a feature whose pull request a "
            "person merged into main, or revises an open implementation with feedback.",
            tags=["sdlc"],
        ),
        AgentSkill(
            id="review",
            name="Review a pull request",
            description="ci_workflow_agent's security and quality reviews of an open pull request in the team's "
            "repositories: a comment-only review and a Jira task for serious findings.",
            tags=["sdlc"],
        ),
        AgentSkill(
            id="confirm",
            name="Raise a confirmed incident or bug in Jira",
            description="operations_agent creates the one Jira issue of an incident or bug record whose pull request a "
            "person merged into main on the team's control repository, after a team member confirmed it (DEC-0030).",
            tags=["sdlc", "operations"],
        ),
    ]
    return AgentCard(
        name="Agentic SDLC event gateway",
        description="Runs of the event agents, requested for a team member by a declared caller (DEC-0018).",
        version="1.0.0",
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=skills,
    )


def _key(value: str) -> str:
    return value if ID.match(value) else hashlib.sha256(value.encode()).hexdigest()


def _owner(context: ServerCallContext) -> str:
    name = context.user.user_name if context.user and context.user.is_authenticated else ""
    if not name or not ID.match(name):
        raise PermissionError("no verified user")
    return name


def request_of(context: RequestContext) -> dict[str, Any]:
    """The request's fields: the message's data part, or its text as JSON."""
    message = context.message
    parts = list(message.parts) if message else []
    for data in get_data_parts(parts):
        if isinstance(data, dict):
            return data
    try:
        found = json.loads(context.get_user_input() or "")
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise Refused("invalid_request", "send a data part: {skill, repository, number}")
    return found


class GatewayTaskStore(TaskStore):
    """Each requester's A2A tasks under `events/a2a/<user>/`; a task that has not ended follows its runs' records."""

    def __init__(self, store: EventStore) -> None:
        self.store = store

    def _name(self, task_id: str, user: str) -> str:
        return f"a2a/{user}/{_key(task_id)}.json"

    async def save(self, task: Task, context: ServerCallContext) -> None:
        name = self._name(task.id, _owner(context))
        found = await self.store.read(name) or {}
        await self.store.write(name, {**found, "task": json_format.MessageToDict(task)})

    async def remember(self, task_id: str, user: str, runs: list[str]) -> None:
        name = self._name(task_id, user)
        found = await self.store.read(name) or {}
        await self.store.write(name, {**found, "runs": runs})

    async def get(self, task_id: str, context: ServerCallContext) -> Task | None:
        name = self._name(task_id, _owner(context))
        found = await self.store.read(name)
        if not found or not found.get("task"):
            return None
        task = json_format.ParseDict(found["task"], Task(), ignore_unknown_fields=True)
        runs = found.get("runs") or []
        ended = task.status.state in (
            TaskState.TASK_STATE_COMPLETED,
            TaskState.TASK_STATE_FAILED,
            TaskState.TASK_STATE_REJECTED,
            TaskState.TASK_STATE_CANCELED,
        )
        if runs and not ended:
            task = await self._follow(task, runs)
            await self.store.write(name, {**found, "task": json_format.MessageToDict(task)})
        return task

    async def _follow(self, task: Task, runs: list[str]) -> Task:
        records = [await self.store.read(record_of(r)) for r in runs]
        statuses = [(r or {}).get("status", "queued") for r in records]
        del task.artifacts[:]
        for run, record in zip(runs, records, strict=True):
            if record and record.get("status") not in (None, "running"):
                result = {"run_id": run, "status": record.get("status"), **(record.get("result") or {})}
                task.artifacts.append(new_data_artifact(name=run.split(":")[0], data=result))
        if all(s not in ("queued", "running") for s in statuses):
            failed = [
                r
                for r, rec in zip(runs, records, strict=True)
                if (rec or {}).get("status") != "done" or ((rec or {}).get("result") or {}).get("status") not in DONE
            ]
            if failed:
                task.status.state = TaskState.TASK_STATE_FAILED
                reasons = [
                    str(((rec or {}).get("result") or {}).get("reason") or (rec or {}).get("status")) for rec in records
                ]
                task.status.message.CopyFrom(new_text_message("; ".join(sorted(set(reasons))), task_id=task.id))
            else:
                task.status.state = TaskState.TASK_STATE_COMPLETED
                task.status.message.CopyFrom(new_text_message(f"{len(runs)} run(s) done", task_id=task.id))
        elif any(s == "running" for s in statuses):
            task.status.state = TaskState.TASK_STATE_WORKING
        return task

    async def list(self, params: ListTasksRequest, context: ServerCallContext) -> ListTasksResponse:
        return ListTasksResponse()  # a requester follows the tasks it started

    async def delete(self, task_id: str, context: ServerCallContext) -> None:
        await self.store.delete(self._name(task_id, _owner(context)))


class RequestExecutor(AgentExecutor):
    def __init__(self, gateway: "Gateway", tasks: GatewayTaskStore) -> None:
        self.gateway, self.tasks = gateway, tasks

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user: Requester = context.call_context.user  # type: ignore[assignment]
        task_id, context_id = context.task_id or "", context.context_id or ""
        if context.current_task is None:
            await event_queue.enqueue_event(new_task(task_id, context_id, TaskState.TASK_STATE_SUBMITTED))
        updater = TaskUpdater(event_queue, task_id, context_id)
        fields = {"user_id": user.identity.user_id, "surface": user.identity.surface, "origin_surface": user.origin}
        try:
            runs = await self.gateway.request(user.identity, user.origin, request_of(context))
        except Refused as exc:
            audit("request.refused", reason=exc.code, task_id=task_id, **fields)
            await updater.reject(new_text_message(f"{exc.code}: {exc.message}", context_id=context_id, task_id=task_id))
            return
        await self.tasks.remember(task_id, user.identity.user_id, runs)
        audit("request.accepted", runs=len(runs), task_id=task_id, **fields)
        note = f"Requested {len(runs)} run(s); get this task to follow them."
        await updater.update_status(
            TaskState.TASK_STATE_WORKING, new_text_message(note, context_id=context_id, task_id=task_id)
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise Refused("not_supported", "a requested run cannot be cancelled here")


REVISION = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def check_request(data: Mapping[str, Any]) -> tuple[str, str, int, dict[str, str]]:
    """(skill, repository, number, inputs) of a request, or Refused."""
    skill = str(data.get("skill") or "")
    if skill not in SKILLS:
        raise Refused("invalid_request", f"skill is one of {', '.join(SKILLS)}")
    repository = str(data.get("repository") or "")
    if not re.match(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$", repository):
        raise Refused("invalid_request", "repository is the pull request's owner/name")
    number = data.get("number")
    if isinstance(number, float) and number.is_integer():
        number = int(number)  # a data part's numbers arrive as floats
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise Refused("invalid_request", "number is the pull request's number")
    inputs: dict[str, str] = {}
    if skill == "implement":
        if data.get("repo"):
            inputs["repo"] = str(data["repo"])[:200]
        if data.get("feedback"):
            feedback = str(data["feedback"])
            if len(feedback) > MAX_FEEDBACK:
                raise Refused("invalid_request", f"feedback is at most {MAX_FEEDBACK} characters")
            inputs["feedback"] = feedback
        if data.get("revision"):
            revision = str(data["revision"])
            if not REVISION.match(revision):
                raise Refused("invalid_request", "revision is the request's token (letters, digits, - and _)")
            inputs["revision"] = revision
    return skill, repository, number, inputs
