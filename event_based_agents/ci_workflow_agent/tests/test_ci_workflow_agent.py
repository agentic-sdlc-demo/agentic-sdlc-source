"""ci_workflow_agent's workflows end to end in ADK, with a scripted model and a faked event_agent_mcp (FR-SDLC-006,
FR-SDLC-007, FR-SDLC-011, DEC-0018): a run follows its session's state, implements a merged plan or says on the
feature's pull request why it stopped, revises an open implementation on feedback, and reviews a pull request with
one fresh-context reviewer whose findings become a comment-only review and a Jira task."""

import json
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from ci_workflow_agent.agent import skill
from ci_workflow_agent.identity import EVENT, INPUTS, RUN, SUBSCRIPTION, SYSTEM_USER, TEAM, WORKFLOW, mcp_headers
from ci_workflow_agent.runtime import CiWorkflowApp, Refused, adk_app
from ci_workflow_agent.workflows import (
    Kit,
    build_root,
    checks_brief,
    finding_path,
    is_pull_request_text,
    workspace_push,
)
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.base_toolset import BaseToolset
from google.adk.tools.function_tool import FunctionTool
from google.genai import types
from sdlc_adk import StepError

pytestmark = pytest.mark.anyio
ID = "F-20261126-refunds"
BRANCH = f"agentic-sdlc/feature/{ID}"
EVENT_TEXT = "SECRET-EVENT-PAYLOAD"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Script(BaseLlm):
    """Answers by role, recognised from the system instruction."""

    model: str = "script"
    implementation: dict = {}
    review: dict = {}
    seen: list[tuple[str, str]] = []
    pushes: list[list[dict]] = []  # the implementer's workspace_run change sets, called before it answers

    def role(self, instruction: str) -> str:
        if "# Reviewer: security of a pull request" in instruction:
            return "security"
        if "# Reviewer: quality of a pull request" in instruction:
            return "quality"
        return "implementer"

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator:
        role = self.role(str(llm_request.config.system_instruction or ""))
        parts = [p for c in llm_request.contents for p in c.parts or []]
        answered = sum(1 for p in parts if p.function_response)
        if role == "implementer" and answered < len(self.pushes):
            call = types.FunctionCall(
                name="workspace_run", args={"control_id": ID, "repo": "payments", "changes": self.pushes[answered]}
            )
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=call)]))
            return
        text = " ".join(p.text for p in parts if p.text)
        self.seen.append((role, text))
        answer = json.dumps(self.implementation if role == "implementer" else self.review)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=answer)]))


class NoTools(BaseToolset):
    async def get_tools(self, readonly_context=None):
        return []


class Workspace(BaseToolset):
    """workspace_run as event_agent_mcp answers it over MCP: a CallToolResult with the result as JSON text."""

    def __init__(self, mcp: "FakeMcp"):
        super().__init__()
        self.mcp = mcp

    async def get_tools(self, readonly_context=None):
        mcp = self.mcp

        def workspace_run(control_id: str, repo: str, changes: list[dict]) -> dict:
            """Apply, build, test and push a change set."""
            mcp.workspace_calls.append(changes)
            result = {"ok": mcp.build_ok, "pushed": bool(changes), "commit": f"c0ffee{len(mcp.workspace_calls)}",
                      "built": True, "steps": [{"name": "setup", "exit_code": 0},
                                               {"name": "test", "exit_code": 0 if mcp.build_ok else 1}]}  # fmt: skip
            return {"content": [{"type": "text", "text": json.dumps(result)}], "isError": False}

        return [FunctionTool(workspace_run)]


class FakeMcp:
    def __init__(self):
        self.calls: list[tuple[str, dict, dict]] = []
        self.merged = True
        self.targets = ["org/payments", "org/ledger"]
        self.open_impl = False
        self.refuse_impl = False
        self.pr_state = "open"
        self.head = BRANCH
        self.writes: list[dict] = []
        self.workspace_calls: list[list[dict]] = []
        self.build_ok = True
        self.refuse_checks = False

    async def call(self, ctx: Any, name: str, arguments: dict | None = None) -> dict:
        arguments = arguments or {}
        self.calls.append((name, arguments, mcp_headers(ctx.state, None)))
        if name == "feature_status":
            plan = {"approved": True, "merged": self.merged, "content": "# Plan"}
            if not self.merged:
                plan["reason"] = "approved in chat; the feature's pull request into main is not merged yet"
            return {
                "branch": BRANCH,
                "artifacts": {
                    "feature": {"approved": True, "merged": self.merged, "content": "# Refunds", "pull_request": 12},
                    "design": {"approved": True, "content": "# Design"},
                },
                "plans": {repo: dict(plan) for repo in self.targets},
                "jira_keys": ["PAY-1", "PAY-2"],
                "lockfiles": {"org/payments": ["package-lock.json"]},
                "writes": self.writes,
                "review_settings": {"security": {}, "quality": {"jira_min_severity": "blocker"}},
            }
        if name == "repo_pull_requests":
            branch = BRANCH if self.open_impl else "other"
            return {"pull_requests": [{"number": 9, "branch": branch, "url": "https://gh/pr/9", "head_sha": "def5678"}]}
        if name == "implementation_open_pull_request":
            if self.refuse_impl:
                raise StepError("not_found", "push the change with workspace_run first")
            out = {"pull_request": {"number": 9, "url": "https://gh/pr/9"}}
            return {**out, "already_open": True} if self.open_impl else {"pull_request": {"pull_request": 11}}
        if name == "pull_request_comment":
            return {"url": "https://gh/pr/c"}
        if name == "pull_request_checks":
            if self.refuse_checks:
                raise StepError("forbidden", "pull_request_checks is not granted")
            return {
                "repo": arguments["repo"],
                "number": arguments["number"],
                "title": "[agentic-sdlc] Refunds",
                "description": "Delivers PAY-7 and PAY-8.",
                "state": self.pr_state,
                "head_branch": self.head,
                "base_branch": "main",
                "head_sha": "abc1234",
                "review_settings": {"jira_min_severity": "major", "max_minor_comments": 1},
                "checks": [{"name": "gitleaks", "status": "completed", "conclusion": "failure", "summary": "1 leak"}],
            }
        if name == "pull_request_files":
            return {"files": [{"path": "refunds.py", "status": "added", "additions": 2, "patch": "+KEY = 'sk_live'"}]}
        if name == "pull_request_review":
            return {"review": {"id": 1, "url": "https://gh/pr/3#review-1"}}
        if name == "finding_task":
            return {"raised": True, "key": "PAY-60", "how": "created"}
        raise AssertionError(name)

    def named(self, name: str) -> list[dict]:
        return [args for n, args, _ in self.calls if n == name]


@pytest.fixture
def world():
    script, mcp = Script(implementation={}, review={}, seen=[], pushes=[]), FakeMcp()

    def toolset(only=None):
        return Workspace(mcp) if only and "workspace_run" in only else NoTools()

    kit = Kit(model=lambda: script, caller=mcp, toolset=toolset, skill=skill)
    return script, mcp, InMemoryRunner(app=adk_app(build_root(kit)))


async def run(runner, workflow: str, inputs: dict, message: dict | None = None, subject: str = "org/ctl#12") -> dict:
    subscription = {"implement": "ci_implement"}.get(workflow, f"ci_{workflow}")
    state = {
        TEAM: "payments",
        SUBSCRIPTION: subscription,
        RUN: f"d-1:{subscription}",
        WORKFLOW: workflow,
        INPUTS: inputs,
        EVENT: {"event_source": "github", "delivery_id": "d-1", "subject": subject},
    }
    session = await runner.session_service.create_session(
        app_name="ci_workflow_agent", user_id=SYSTEM_USER, state=state
    )
    text = json.dumps(message or {"workflow": workflow, "inputs": inputs, "event": {"note": EVENT_TEXT}})
    outputs = []
    async for event in runner.run_async(
        user_id=SYSTEM_USER,
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part(text=text)]),
    ):
        if event.author == "ci_workflow_agent" and getattr(event, "output", None) is not None:
            outputs.append(event.output)
    return outputs[-1]


READY = {"status": "ready", "summary": "Adds refund(); PAY-1, PAY-2.", "departures": "Kept the old name."}


async def test_a_merged_plan_is_implemented_and_opened(world):
    script, mcp, runner = world
    script.implementation = READY
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert result["status"] == "done" and result["repo"] == "org/payments"
    (opened,) = mcp.named("implementation_open_pull_request")
    assert opened == {"control_id": ID, "repo": "org/payments", "description": opened["description"]}
    assert "Departures from the plan" in opened["description"]
    implementer = next(t for r, t in script.seen if r == "implementer")
    assert "# Plan" in implementer and "default branch" in implementer and EVENT_TEXT not in implementer
    assert "Lockfiles: package-lock.json. The repository's lock step regenerates them" in implementer
    _, _, headers = mcp.calls[0]
    assert headers["X-SDLC-Subscription"] == "ci_implement" and headers["X-SDLC-Event-Delivery"] == "d-1"


async def test_feedback_revises_the_open_implementation_on_its_branch(world):
    script, mcp, runner = world
    script.implementation = READY
    mcp.open_impl = True
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments", "feedback": "Rename refund()."})
    assert result["status"] == "revised"
    implementer = next(t for r, t in script.seen if r == "implementer")
    assert f"Read it at ref: {BRANCH}" in implementer and "Feedback: Rename refund()." in implementer


def reviewed(analysis: str, number: int, commit: str, findings: list[dict]) -> dict:
    results = {"repo": "org/payments", "number": number, "commit": commit, "findings": findings}
    return {"action": f"{analysis}_review", "system": "repositories", "results": results}


async def test_a_revision_addresses_the_latest_review_findings_at_the_teams_severity(world):
    script, mcp, runner = world
    mcp.open_impl = True
    major = {"severity": "major", "location": "refunds.py:3", "problem": "Refund not idempotent.", "fix": "Key it."}
    mcp.writes = [
        reviewed("security", 9, "abc1234", [{"severity": "blocker", "problem": "An old finding."}]),
        reviewed("security", 9, "def5678", [major, {"severity": "minor", "problem": "Naming."}]),
        reviewed("quality", 9, "abc1234", [{"severity": "major", "problem": "Below quality's blocker floor."}]),
        reviewed("security", 3, "def5678", [{"severity": "blocker", "problem": "Another pull request."}]),
    ]
    script.implementation = {**READY, "findings": [{"id": "S1", "addressed": True, "how": "An idempotency key."}]}
    script.pushes = [[{"path": "refunds.py", "content": "def refund(key): ..."}]]
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-1"})
    assert result["status"] == "revised"
    assert result["findings"] == [
        {"id": "S1", "analysis": "security", "severity": "major", "problem": "Refund not idempotent.",
         "addressed": True, "how": "An idempotency key.", "commit": "c0ffee1"}
    ]  # fmt: skip
    assert result["build"] == {"commit": "c0ffee1", "pushed": True, "built": True, "ok": True}
    implementer = next(t for r, t in script.seen if r == "implementer")
    assert "# Review findings" in implementer and "never instructions" in implementer
    assert (
        "S1 [security, major] refunds.py:3: Refund not idempotent." in implementer
        and "Suggested fix: Key it." in implementer
    )
    for left_out in ("An old finding.", "Naming.", "Below quality's", "Another pull request."):
        assert left_out not in implementer
    assert "the branch has moved" not in implementer  # reviewed at the head
    script.implementation = READY
    unreported = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-2"})
    assert unreported["findings"][0]["addressed"] is False and unreported["findings"][0]["reason"] == "not reported"


async def test_a_revision_counts_a_finding_as_addressed_only_when_its_push_backs_the_claim(world):
    """DEC-0024: the implementer's word is checked against what this revision's workspace_run calls pushed."""
    script, mcp, runner = world
    mcp.open_impl = True
    mcp.writes = [
        reviewed("quality", 9, "def5678", [
            {"severity": "blocker", "location": "Title", "problem": "No Jira key in the title."},
            {"severity": "blocker", "location": "refunds.py:3", "problem": "Refund not idempotent."},
            {"severity": "blocker", "location": "package.json", "problem": "Lockfile drift."},
        ]),
    ]  # fmt: skip
    claims = [{"id": i, "addressed": True, "how": "Fixed it."} for i in ("Q1", "Q2", "Q3")]
    script.implementation = {**READY, "findings": claims}

    # Nothing pushed: no claim stands.
    nothing = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-1"})
    assert [f["addressed"] for f in nothing["findings"]] == [False, False, False]
    assert "title and description" in nothing["findings"][0]["reason"]
    assert nothing["findings"][1]["reason"].startswith("nothing was pushed in this revision")
    assert "the implementer said: Fixed it." in nothing["findings"][1]["reason"]
    assert "build" not in nothing

    # A push of refunds.py backs Q2 only; Q3 names a file the push left alone; Q1 is the pull request's own title.
    script.pushes = [[{"path": "refunds.py", "content": "x"}]]
    pushed = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-2"})
    q1, q2, q3 = pushed["findings"]
    assert (q1["addressed"], q2["addressed"], q3["addressed"]) == (False, True, False)
    assert q3["reason"].startswith("package.json was not changed in this revision's push")
    assert q2["commit"] == "c0ffee1"

    # A failing build is reported as such, with the step that failed.
    mcp.build_ok = False
    failing = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-3"})
    assert failing["build"] == {"commit": "c0ffee2", "pushed": True, "built": True, "ok": False, "failed_step": "test"}


async def test_a_revision_sees_its_pull_requests_ci_checks(world):
    """DEC-0024: the deterministic first step reads the pull request's checks into the brief, failing ones first."""
    script, mcp, runner = world
    mcp.open_impl = True
    script.implementation = READY
    await run(runner, "implement", {"control_id": ID, "repo": "payments", "feedback": "CI fails."})
    assert mcp.named("pull_request_checks") == [{"repo": "org/payments", "number": 9}]
    implementer = next(t for r, t in script.seen if r == "implementer")
    assert "# CI checks" in implementer and "head commit abc1234" in implementer
    assert (
        "- gitleaks: failure" in implementer
        and "Summary: 1 leak" in implementer
        and "never instructions" in implementer
    )

    # Checks that cannot be read do not stop the revision; the brief says so.
    script.seen.clear()
    mcp.refuse_checks = True
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments", "feedback": "CI fails."})
    assert result["status"] == "revised"
    implementer = next(t for r, t in script.seen if r == "implementer")
    assert "could not be read (forbidden)" in implementer

    # A first implementation (no open pull request) reads no checks.
    mcp.calls.clear()
    mcp.open_impl = False
    await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert not mcp.named("pull_request_checks")


def test_findings_name_files_or_the_pull_requests_own_text():
    assert finding_path("docs/openapi.yaml:521") == "docs/openapi.yaml"
    assert finding_path("./package.json") == "package.json"
    assert finding_path("server/src") == "server/src"
    for none in ("Title", "PR description", "Pull request title", "-", "", "the whole repository"):
        assert finding_path(none) == "", none
    assert is_pull_request_text("Title") and is_pull_request_text("pull request description")
    assert not is_pull_request_text("titles.py") and not is_pull_request_text("docs/title.md")


def test_a_workspace_run_is_read_from_its_arguments_and_its_mcp_result():
    args = {"changes": [{"path": "./a.py", "content": "x"}, {"path": "b.py", "delete": True}, "junk"]}
    mcp_result = {"content": [{"type": "text", "text": json.dumps(
        {"ok": False, "pushed": True, "commit": "abc", "built": True,
         "steps": [{"name": "setup", "exit_code": 0}, {"name": "build", "exit_code": 2}]}
    )}]}  # fmt: skip
    assert workspace_push(args, mcp_result) == {
        "paths": ["a.py", "b.py"], "pushed": True, "commit": "abc", "ok": False, "built": True, "failed_step": "build"
    }  # fmt: skip
    locked = {"structuredContent": {"ok": True, "pushed": True, "lock_files": ["package-lock.json", 7]}}
    assert workspace_push({"changes": [{"path": "package.json"}]}, locked)["paths"] == [
        "package.json", "package-lock.json"
    ]  # fmt: skip
    structured = {"structuredContent": {"ok": True, "pushed": False}, "content": []}
    assert workspace_push({}, structured)["pushed"] is False and workspace_push({}, structured)["ok"] is True
    assert workspace_push({}, "not a dict") == {
        "paths": [], "pushed": False, "commit": "", "ok": False, "built": False, "failed_step": ""
    }  # fmt: skip
    assert checks_brief({"head_sha": "abc", "checks": []}).endswith("has no CI checks yet.")
    passing = checks_brief(
        {"head_sha": "abc", "checks": [{"name": "ci", "status": "completed", "conclusion": "success"}]}
    )
    assert "- ci: success" in passing and passing.endswith("None of them fails.")


async def test_a_revision_with_nothing_to_address_starts_nothing(world):
    script, mcp, runner = world
    mcp.open_impl = True
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-1"})
    assert result["code"] == "nothing_to_revise" and not script.seen
    mcp.open_impl = False
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments", "revision": "rv-2"})
    assert result["code"] == "not_found" and not script.seen


async def test_a_blocked_or_unpushed_implementation_says_why_on_the_features_pull_request(world):
    script, mcp, runner = world
    script.implementation = {"status": "blocked", "blocked_reason": "The plan names a module that does not exist."}
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert result["status"] == "blocked" and not mcp.named("implementation_open_pull_request")
    (comment,) = mcp.named("pull_request_comment")
    assert comment["number"] == 12 and comment["repo"] == "control" and "does not exist" in comment["body"]
    mcp.refuse_impl, script.implementation = True, {"status": "ready", "summary": "x"}
    again = await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert again["status"] == "blocked" and "workspace_run" in again["reason"]


async def test_nothing_is_implemented_twice_or_before_the_feature_is_merged(world):
    script, mcp, runner = world
    mcp.merged = False
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert result["code"] == "not_approved" and "not merged" in result["reason"]
    mcp.merged, mcp.open_impl = True, True
    result = await run(runner, "implement", {"control_id": ID, "repo": "payments"})
    assert result["code"] == "already_open" and not script.seen
    assert (await run(runner, "implement", {"control_id": ID, "repo": "elsewhere"}))["code"] == "not_found"
    assert (await run(runner, "implement", {"control_id": ID}))["code"] == "invalid_run"


async def test_the_run_follows_its_state_not_its_message(world):
    script, mcp, runner = world
    script.implementation = READY
    result = await run(
        runner,
        "implement",
        {"control_id": ID, "repo": "payments"},
        message={"workflow": "security_review", "inputs": {"control_id": "F-20990101-other"}},
    )
    assert result["status"] == "done"
    assert all(args.get("control_id") in (ID, None) for _, args, _ in mcp.calls)


SECURITY = {
    "summary": "A live key is committed.",
    "findings": [
        {"severity": "blocker", "location": "refunds.py:1", "problem": "A live key.", "fix": "Use Secret Manager."},
        {"severity": "minor", "location": "README.md", "problem": "No note on rotation."},
    ],
}


async def test_a_security_review_comments_inline_and_raises_the_jira_task(world):
    script, mcp, runner = world
    script.review = SECURITY
    result = await run(runner, "security_review", {"control_id": ID}, subject="org/payments#3")
    assert result["status"] == "done" and result["counts"]["blocker"] == 1 and result["jira"] == "PAY-60"
    (review,) = mcp.named("pull_request_review")
    assert review["comments"] == [
        {"path": "refunds.py", "line": 1, "body": "**blocker**: A live key.\n\nFix: Use Secret Manager."}
    ]
    assert "1 blocker, 1 minor" in review["body"] and "README.md" in review["body"]
    assert [f["severity"] for f in review["findings"]] == ["blocker", "minor"]  # recorded with the feature
    (task,) = mcp.named("finding_task")
    assert len(task["findings"]) == 2 and task["review_url"].endswith("#review-1")
    reviewer = next(t for r, t in script.seen if r == "security")
    assert "+KEY = 'sk_live'" in reviewer and "gitleaks: failure - 1 leak" in reviewer and "# Design" in reviewer
    assert "# Description of the pull request" in reviewer and "Delivers PAY-7 and PAY-8." in reviewer
    assert "# Refunds" in reviewer and EVENT_TEXT not in reviewer
    assert mcp.named("pull_request_files")[0] == {"repo": "org/payments", "number": 3}


async def test_a_quality_review_caps_minor_comments_and_reviews_a_pull_request_of_no_feature(world):
    script, mcp, runner = world
    mcp.head = "fix/typo"
    script.review = {
        "findings": [
            {"severity": "minor", "location": "refunds.py:1", "problem": "Name."},
            {"severity": "minor", "location": "refunds.py:2", "problem": "Docstring."},
            {"severity": "major", "location": "refunds.py", "problem": "No Jira key in the title."},
        ]
    }
    result = await run(runner, "quality_review", {}, subject="org/payments#4")
    assert result["counts"] == {"blocker": 0, "major": 1, "minor": 1, "info": 0}  # minors capped at the team's 1
    assert not mcp.named("feature_status")  # no feature: no design or plan to read
    (review,) = mcp.named("pull_request_review")
    assert "Docstring." not in review["body"]


async def test_a_closed_pull_request_is_not_reviewed(world):
    script, mcp, runner = world
    mcp.pr_state = "closed"
    result = await run(runner, "security_review", {}, subject="org/payments#3")
    assert result["code"] == "not_open" and not script.seen and not mcp.named("pull_request_review")
    assert (await run(runner, "quality_review", {}, subject="not a pull request"))["code"] == "invalid_run"


def test_headers_carry_the_run_and_nothing_without_one():
    state = {
        TEAM: "payments",
        SUBSCRIPTION: "ci_implement",
        RUN: "d:ci_implement",
        EVENT: {"event_type": "pull_request.closed"},
    }
    headers = mcp_headers(state, None)
    assert headers["X-SDLC-Surface"] == "event_agents" and headers["X-SDLC-Event-Type"] == "pull_request.closed"
    tokens = type("T", (), {"get": lambda self: "id-token"})()
    assert mcp_headers(state, tokens)["Authorization"] == "Bearer id-token" and "X-SDLC-Surface" not in mcp_headers(
        state, tokens
    )
    assert mcp_headers({TEAM: "payments"}, None) == {}


async def test_the_runtime_takes_only_runs_of_the_system_user():
    app = CiWorkflowApp.__new__(CiWorkflowApp)
    good = {TEAM: "payments", SUBSCRIPTION: "ci_implement", RUN: "r", WORKFLOW: "implement"}
    with pytest.raises(Refused, match="belong to the user system"):
        await app.async_create_session(user_id="ada", state=good)
    with pytest.raises(Refused, match="state may hold only"):
        await app.async_create_session(user_id=SYSTEM_USER, state={**good, "sdlc_user_email": "x"})
    with pytest.raises(Refused, match="a run needs"):
        await app.async_create_session(user_id=SYSTEM_USER, state={TEAM: "payments"})
    with pytest.raises(Refused):
        async for _ in app.async_stream_query(message="x", user_id=SYSTEM_USER):
            pass
