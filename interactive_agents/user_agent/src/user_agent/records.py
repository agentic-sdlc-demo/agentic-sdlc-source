"""Incident and bug records in chat (DEC-0030, FR-SDLC-010).

operations_agent keeps each record as a team artifact; a member of the team confirms one here:

- `confirm_record`: reads the record, shows it and asks the user to confirm it (the kind, the title and the text are
  the user's to change, passed in as they said them); on their yes, user_agent_mcp commits it as the user to the
  team's control repository and opens its pull request into main. A person merging it approves its one Jira issue.
- `request_record_issue`: once the record's pull request is merged, asks the event gateway over A2A to run
  operations_agent's `incident_confirm` for it (`{skill: confirm, repository, number}`): for a merge whose webhook was
  missed, or done outside the chat. The gateway starts one run per merge, however often it is asked.
"""

import re
from typing import Any

from google.adk.agents.context import Context
from google.adk.events import RequestInput
from google.adk.workflow import Workflow
from pydantic import BaseModel, Field

from user_agent.mcp_client import StepError
from user_agent.questions import record_question
from user_agent.runs import _send
from user_agent.workflows import Kit, _end, _node, _stop, _yes, with_scope

FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n?", re.S)


class ConfirmRecordIn(BaseModel):
    team: str
    fingerprint: str = Field(description="The record's fingerprint: the name of its team artifact.")
    kind: str = Field("", description="incident or bug, only when the user changes it; the record's own if empty.")
    title: str = Field("", max_length=150, description="A new title, only when the user gives one.")
    content: str = Field("", description="The record's text as the user changed it; the record's own if empty.")


class RecordIssueIn(BaseModel):
    team: str
    fingerprint: str = Field(description="The record's fingerprint.")


def confirm_record(kit: Kit) -> Workflow:
    p = "confirm_record"
    key = f"sdlc_wf:{p}:record"

    async def read(ctx: Context, node_input: Any):
        fp = node_input["fingerprint"]
        try:
            found = await kit.caller.call(ctx, "artifact_read", {"name": fp, "team": node_input["team"]})
        except StepError as exc:
            if exc.code == "not_found":
                return _stop(
                    ctx, f"team {node_input['team']} has no record {fp} (records are kept 30 days)", "not_found"
                )
            return _stop(ctx, exc.message or exc.code, exc.code)
        if found.get("state") == "confirmed" and found.get("jira"):
            return _stop(ctx, f"{fp} is already confirmed: its Jira issue is {found['jira']}", "already_done")
        kind = node_input.get("kind") or found.get("kind") or "incident"
        if kind not in ("incident", "bug"):
            return _stop(ctx, "a record is an incident or a bug", "invalid_argument")
        record = {
            "team": node_input["team"],
            "fingerprint": fp,
            "kind": kind,
            "title": node_input.get("title") or found.get("title") or fp,
            "content": node_input.get("content") or FRONT_MATTER.sub("", found.get("content") or "", count=1).strip(),
            "changed": [k for k in ("kind", "title", "content") if node_input.get(k)],
        }
        ctx.state[key] = record
        ctx.route = "go"
        return record

    async def ask(ctx: Context, node_input: Any):
        asked = record_question(node_input)
        yield RequestInput(
            message=asked["message"],
            payload={
                "kind": "record_confirmation",
                "summary": asked["summary"],
                "document": asked["document"],
                "fingerprint": node_input["fingerprint"],
            },
        )

    async def publish(ctx: Context, node_input: Any):
        if not _yes(node_input):
            return _stop(ctx, "the user did not confirm it; nothing was written", "not_approved")
        record = ctx.state[key]
        args = {"fingerprint": record["fingerprint"], "kind": record["kind"]}
        if "title" in record["changed"]:
            args["title"] = record["title"]
        if "content" in record["changed"]:
            args["content"] = record["content"]
        try:
            out = await kit.caller.call(ctx, "record_publish", args)
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        ctx.route = "done"
        return {
            "status": "already_open" if out.get("already_open") else "published",
            "fingerprint": record["fingerprint"],
            "kind": out.get("kind") or record["kind"],
            "pull_request": out.get("pull_request"),
            "repository": out.get("repository"),
            "next": "Someone on the team reviews and merges the pull request; its Jira issue then follows on its own. "
            "If it does not, ask for it (request_record_issue) once the pull request is merged.",
        }

    read_n, ask_n, publish_n, end = (
        _node(read, f"{p}_read"),
        _node(ask, f"{p}_ask"),
        _node(publish, f"{p}_publish"),
        _end(f"{p}_end"),
    )
    return Workflow(
        name=p,
        description="Only when a member of the team wants an incident or bug record (a team artifact from "
        "operations_agent) to become a Jira issue: shows the record, asks the user to confirm it, then opens its pull "
        "request on the team's control repository as the user. The Jira issue follows once a person merges it. Pass a "
        "kind, title or text only when the user changes them.",
        input_schema=ConfirmRecordIn,
        edges=[
            *with_scope(kit, p, ConfirmRecordIn, read_n, end),
            (read_n, {"go": ask_n, "stop": end}),
            (ask_n, publish_n),
            (publish_n, {"done": end, "stop": end}),
        ],
    )


def request_record_issue(kit: Kit) -> Workflow:
    p = "request_record_issue"

    async def ask(ctx: Context, node_input: Any):
        fp = node_input["fingerprint"]
        try:
            status = await kit.caller.call(ctx, "record_status", {"fingerprint": fp})
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        pr = status.get("pull_request") or {}
        if status.get("state") != "merged" or not pr.get("number"):
            where = f" ({pr['url']})" if pr.get("url") else ""
            state = str(status.get("state") or "not_published").replace("_", " ")
            return _stop(ctx, f"{fp}'s pull request is {state}{where}: a person merges it first", "not_merged")
        data = {"skill": "confirm", "repository": status["repository"], "number": int(pr["number"])}
        return await _send(kit, ctx, data, "confirm", fp)

    ask_n, end = _node(ask, f"{p}_ask"), _end(f"{p}_end")
    return Workflow(
        name=p,
        description="Once a person has merged an incident or bug record's pull request on the control repository: "
        "ask operations_agent to write its Jira issue, if the merge did not start it already. Returns at once; ask "
        "how it is going (run_status) for the issue's key.",
        input_schema=RecordIssueIn,
        edges=[*with_scope(kit, p, RecordIssueIn, ask_n, end), (ask_n, {"done": end, "stop": end})],
    )


def record_workflows(kit: Kit) -> list[Workflow]:
    return [confirm_record(kit), request_record_issue(kit)]
