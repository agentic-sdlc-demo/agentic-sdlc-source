"""Runs of ci_workflow_agent, requested by user_agent over A2A through the event gateway (DEC-0018).

user_agent only asks and reports. A request names the subject the user picked (the feature's merged pull request, an
open pull request) and at most a target repository and the user's feedback; nothing else of the chat leaves it. The
gateway checks the user, the team and the facts on GitHub, runs them as the system identity and answers with a task;
the task IDs are kept in the session (`sdlc_runs`), so `run_status` can report them later. Asking is not waiting:
every stage returns at once.

- `request_implementation`: once a person merged the feature's pull request, its implementation in every target
  repository with a plan (or the one named).
- `revise_implementation`: the user's feedback on an open implementation pull request; the run changes the same branch.
- `request_reviews`: the security and quality reviews of an open pull request in the team's repositories.
- `run_status`: what became of the session's requests: state, pull requests, reviews and Jira tasks.
"""

import hashlib
import json
import time
import uuid
from typing import Any

from google.adk.agents.context import Context
from google.adk.workflow import START, Workflow
from pydantic import BaseModel, Field
from sdlc_adk import task_summary

from user_agent.mcp_client import StepError
from user_agent.workflows import Kit, _end, _node, _stop, with_scope

RUNS_KEY = "sdlc_runs"  # [{task_id, skill, subject, at}] of this session's requests
MAX_KEPT = 30


class ImplementIn(BaseModel):
    team: str
    control_id: str = Field(description="The feature's control ID; its pull request must be merged into main.")
    repo: str = Field("", description="One target repository (owner/name); every one with a plan if empty.")


class ReviseIn(BaseModel):
    team: str
    control_id: str
    repo: str = Field(description="The target repository of the open implementation pull request (owner/name).")
    feedback: str = Field(
        "",
        description="What the user wants changed, in their words; empty to address only the open review findings.",
        max_length=4_000,
    )


class ReviewsIn(BaseModel):
    team: str
    repository: str = Field(description="The repository of the pull request (owner/name).")
    number: int = Field(description="The pull request's number.", ge=1)


class StatusIn(BaseModel):
    team: str = ""


def _remember(ctx: Context, task: dict[str, Any], skill: str, subject: str) -> None:
    kept = [r for r in ctx.state.get(RUNS_KEY) or [] if r.get("task_id") != task.get("id")]
    kept.append({"task_id": task.get("id"), "skill": skill, "subject": subject, "at": int(time.time())})
    ctx.state[RUNS_KEY] = kept[-MAX_KEPT:]


def _message_id(*parts: Any) -> str:
    return "m-" + hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:24] + f"-{time.time_ns()}"


async def _send(kit: Kit, ctx: Context, data: dict[str, Any], skill: str, subject: str) -> dict[str, Any]:
    if kit.runs is None:
        return _stop(ctx, "requesting runs is not set up in this environment (no event gateway)", "unavailable")
    try:
        task = await kit.runs.send(ctx, data, _message_id(data))
    except StepError as exc:
        return _stop(ctx, exc.message or exc.code, exc.code)
    summary = task_summary(task)
    if summary["state"] == "rejected":
        return _stop(ctx, summary["message"] or "the event gateway rejected the request", "rejected")
    _remember(ctx, task, skill, subject)
    ctx.route = "done"
    return {
        "status": "requested",
        "skill": skill,
        "subject": subject,
        "task_id": summary["task_id"],
        "state": summary["state"],
        "next": "The runs work on their own; ask how it is going (run_status) to see their pull requests, reviews "
        "and Jira tasks.",
    }


async def _feature_pull_request(kit: Kit, ctx: Context, control_id: str) -> tuple[str, int] | dict[str, Any]:
    """The control repository and number of the feature's merged pull request, or a stop."""
    try:
        status = await kit.caller.call(ctx, "control_status", {"control_id": control_id})
    except StepError as exc:
        return _stop(ctx, exc.message or exc.code, exc.code)
    found = status.get("feature_pull_request") or {}
    if found.get("state") != "merged" or not found.get("number"):
        state = str(found.get("state") or "not opened").replace("_", " ")
        return _stop(ctx, f"{control_id}'s pull request into main is {state}: a person merges it first", "not_merged")
    return status["repository"], int(found["number"])


async def implement(kit: Kit, ctx: Context, control_id: str, repo: str) -> dict[str, Any]:
    """The request for a merged feature's implementation (every target repository with a plan, or `repo`)."""
    found = await _feature_pull_request(kit, ctx, control_id)
    if isinstance(found, dict):
        return found
    repository, number = found
    data = {"skill": "implement", "repository": repository, "number": number}
    if repo:
        data["repo"] = repo
    return await _send(kit, ctx, data, "implement", f"{control_id}{(' in ' + repo) if repo else ''}")


def request_implementation(kit: Kit) -> Workflow:
    p = "request_implementation"

    async def ask(ctx: Context, node_input: Any):
        return await implement(kit, ctx, node_input["control_id"], node_input.get("repo") or "")

    ask_n, end = _node(ask, f"{p}_ask"), _end(f"{p}_end")
    return Workflow(
        name=p,
        description="Once a person has merged the feature's pull request into main: ask ci_workflow_agent to "
        "implement the feature in every target repository with a plan (or the one named). Returns at once; the "
        "implementation pull requests come from ci_workflow_agent.",
        input_schema=ImplementIn,
        edges=[*with_scope(kit, p, ImplementIn, ask_n, end), (ask_n, {"done": end, "stop": end})],
    )


def revise_implementation(kit: Kit) -> Workflow:
    p = "revise_implementation"

    async def ask(ctx: Context, node_input: Any):
        found = await _feature_pull_request(kit, ctx, node_input["control_id"])
        if isinstance(found, dict):
            return found
        repository, number = found
        data = {
            "skill": "implement",
            "repository": repository,
            "number": number,
            "repo": node_input["repo"],
            # Each revision a person asks for is a run of its own; the gateway names it by this token (DEC-0021).
            "revision": "rv-" + uuid.uuid4().hex[:24],
        }
        if node_input.get("feedback"):
            data["feedback"] = node_input["feedback"]
        return await _send(kit, ctx, data, "revise", f"{node_input['control_id']} in {node_input['repo']}")

    ask_n, end = _node(ask, f"{p}_ask"), _end(f"{p}_end")
    return Workflow(
        name=p,
        description="Only when the user asks for a revision of an open implementation pull request: ask "
        "ci_workflow_agent to revise it on the same branch. It addresses the open security and quality review "
        "findings, and the user's feedback if they gave any, passed in their words; nothing else of the chat is sent.",
        input_schema=ReviseIn,
        edges=[*with_scope(kit, p, ReviseIn, ask_n, end), (ask_n, {"done": end, "stop": end})],
    )


def request_reviews(kit: Kit) -> Workflow:
    p = "request_reviews"

    async def ask(ctx: Context, node_input: Any):
        data = {"skill": "review", "repository": node_input["repository"], "number": int(node_input["number"])}
        return await _send(kit, ctx, data, "review", f"{node_input['repository']}#{node_input['number']}")

    ask_n, end = _node(ask, f"{p}_ask"), _end(f"{p}_end")
    return Workflow(
        name=p,
        description="Ask ci_workflow_agent for the security and quality reviews of an open pull request in the team's "
        "repositories (implementation pull requests get them on their own). Returns at once.",
        input_schema=ReviewsIn,
        edges=[*with_scope(kit, p, ReviewsIn, ask_n, end), (ask_n, {"done": end, "stop": end})],
    )


def run_status(kit: Kit) -> Workflow:
    p = "run_status"

    async def report(ctx: Context, node_input: Any):
        asked = list(ctx.state.get(RUNS_KEY) or [])
        if not asked:
            return {"status": "none", "requests": [], "next": "Nothing was requested in this chat yet."}
        if kit.runs is None:
            return _stop(ctx, "requesting runs is not set up in this environment (no event gateway)", "unavailable")
        out = []
        for request in reversed(asked[-10:]):
            try:
                found = task_summary(await kit.runs.get(ctx, request["task_id"]))
            except StepError as exc:
                found = {"state": "unknown", "message": exc.message or exc.code, "runs": []}
            out.append({**request, **{k: found[k] for k in ("state", "message", "runs")}})
        return {"status": "reported", "requests": out}

    report_n = _node(report, f"{p}_report")
    return Workflow(
        name=p,
        description="Report what became of the runs requested in this chat (implementations, revisions, reviews): "
        "their state, pull requests, reviews, findings and Jira tasks.",
        input_schema=StatusIn,
        edges=[(START, report_n)],
    )


def run_workflows(kit: Kit) -> list[Workflow]:
    return [request_implementation(kit), revise_implementation(kit), request_reviews(kit), run_status(kit)]
