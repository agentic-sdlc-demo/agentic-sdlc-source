"""The workflows end to end in ADK, with a scripted model and a faked user_agent_mcp (FR-SDLC-002 to FR-SDLC-005,
FR-SDLC-004, FR-KNOW-004, DEC-0012): the chat agent starts a workflow, the workflow pauses for the user with
`adk_request_input`, and the answer resumes it."""

import json
import re
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import pytest
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.base_toolset import BaseToolset
from google.genai import types
from user_agent.agent import INSTRUCTION
from user_agent.identity import EMAIL_KEY, TEAM_KEY
from user_agent.mcp_client import McpCaller, StepError
from user_agent.runtime import adk_app
from user_agent.skills import skill
from user_agent.workflows import Kit, build_workflows

SECRET = "SECRET-CHAT-TEXT"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Script(BaseLlm):
    """Answers by role, recognised from the system instruction. The chat calls the tool named in `calls`."""

    model: str = "script"
    calls: dict[str, tuple[str, dict]] = {}
    design_findings: list[list[dict]] = []  # per review round, review-design's findings
    seen: list[tuple[str, list[str]]] = []

    def role(self, instruction: str) -> str:
        if instruction.startswith("You are user_agent"):
            return "chat"
        if "You now revise" in instruction:
            return "reviser"
        if "Draft from the message" in instruction:
            return "drafter"
        if "constructive sceptic" in instruction:
            return "review-design"
        return "reviewer"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        role = self.role(str(llm_request.config.system_instruction or ""))
        texts = [p.text for c in llm_request.contents for p in c.parts or [] if p.text]
        self.seen.append((role, texts))
        last = llm_request.contents[-1].parts[0]
        if role == "chat":
            if last.text and last.text in self.calls:
                name, args = self.calls[last.text]
                part = types.Part(function_call=types.FunctionCall(name=name, args=args))
            else:
                part = types.Part(text="noted")
        elif role == "drafter":
            part = types.Part(text="```markdown\n# Feature: Refunds\n\n## User stories\n```")
        elif role == "reviser":
            part = types.Part(text="# Feature: Refunds (revised)")
        elif role == "review-design":
            n = sum(1 for r, _ in self.seen if r == "review-design")
            findings = self.design_findings[n - 1] if n <= len(self.design_findings) else []
            part = types.Part(text=json.dumps({"findings": findings}))
        else:
            part = types.Part(text='{"findings": []}')
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


class NoTools(BaseToolset):
    async def get_tools(self, readonly_context=None):
        return []


class FakeMcp:
    """user_agent_mcp as the workflows see it: records each call with the run's team."""

    def __init__(self):
        self.calls: list[tuple[str, dict, str | None]] = []
        self.approved = False
        self.jira_recorded = True
        self.open = False
        self.jira_refuses = False
        self.plan_approved = False
        self.feature_merged = False
        self.saved: dict[str, str] = {}
        self.records: dict[str, dict] = {}  # the team's records (team artifacts, DEC-0030)
        self.record_merged = False

    async def call(self, ctx: Any, name: str, arguments: dict | None = None) -> dict:
        arguments = arguments or {}
        self.calls.append((name, arguments, ctx.state.get(TEAM_KEY)))
        if name == "team_context":  # an empty team context (DEC-0020)
            return {"team": ctx.state.get(TEAM_KEY), "config_version": "v1", "instructions": "", "skills": []}
        if name == "team_systems":
            team = ctx.state.get(TEAM_KEY)
            if team == "risk":
                raise StepError("forbidden", "not a member of that team")
            return {"team": team, "teams": {team: {"repositories": [{"repo": "org/payments", "default": True}]}}}
        if name == "control_publish":
            control_id = arguments["control_id"]
            branch = f"agentic-sdlc/feature/{control_id}"
            kept = [tag for tag in arguments.get("knowledge_tags") or [] if tag != "elsewhere"]
            dropped = sorted(set(arguments.get("knowledge_tags") or []) - set(kept))
            return {
                "control_id": control_id,
                "kind": "design",
                "branch": branch,
                "commit": "c2",
                "knowledge_tags": kept,
                **({"knowledge_tags_dropped": dropped} if dropped else {}),
            }
        if name == "control_status":
            approval = {"path": "p", "published": True, "approved": self.approved, "merged": self.feature_merged}
            if self.approved:
                approval |= {"approved_in": "chat", "commit": "c1"}
            else:
                approval["reason"] = "design.md has no recorded approval"
            writes = [{"action": "create_feature", "results": {"feature": "PAY-1"}}] if self.jira_recorded else []
            plan = {"path": "pp", "published": True, "approved": self.plan_approved, "content": "# Plan"}
            plan["merged"] = self.plan_approved and self.feature_merged
            pr = {"state": "merged" if self.feature_merged else "open", "number": 4, "merged_by": "grace"}
            return {
                "control_id": "F-20261125-refunds",
                "repository": "org/payments-sdlc-control",
                "branch": "agentic-sdlc/feature/F-20261125-refunds",
                "feature_pull_request": pr,
                "plans": {"org/payments": plan},
                "target_repositories": ["org/payments"],
                "jira_keys": ["PAY-1", "PAY-2"],
                "artifacts": {
                    "feature": {**approval, "content": "# Feature: Refunds"},
                    "design": {**approval, "content": "# Design: Refunds"},
                },
                "writes": writes,
                "jira_feature_recorded": self.jira_recorded,
            }
        if name == "jira_search":
            return {"issues": [{"key": "PAY-5", "summary": "Payments 2027", "url": "https://x/PAY-5"}]}
        if name == "feature_open":
            control_id = arguments.get("control_id") or "F-20261126-refunds"
            return {"control_id": control_id, "branch": f"agentic-sdlc/feature/{control_id}"}
        if name == "feature_targets":
            return {"control_id": arguments["control_id"], "repositories": ["org/payments"]}
        if name == "feature_finalize":
            pr = {"pull_request": 4, "url": "https://gh/pr/4", "base": "main"}
            return {
                "control_id": arguments["control_id"],
                "pull_request": pr,
                **({"already_open": True} if self.open else {}),
            }
        if name == "jira_get_issue":
            return {"key": "PAY-1", "status": "In Design", "stories": []}
        if name == "jira_create_feature":
            if self.jira_refuses:
                raise StepError("downstream_invalid", "Jira answered 400 (invalid: issuetype)")
            epic = arguments["epic"].get("key") or "PAY-9"
            return {
                "control_id": arguments["control_id"],
                "epic": {"key": epic, "created": "key" not in arguments["epic"]},
                "feature": {"key": "PAY-1"},
                "stories": ["PAY-2"],
                "reused": [],
            }
        if name == "jira_link_design":
            return {"feature": "PAY-1"}
        if name == "plan_publish":
            branch = f"agentic-sdlc/feature/{arguments['control_id']}"
            return {"control_id": arguments["control_id"], "repo": arguments["repo"], "branch": branch}
        if name == "artifact_save":
            self.saved[arguments["name"]] = arguments["content"]
            return {"name": arguments["name"], "version": 1}
        if name == "artifact_read" and arguments.get("team"):
            if arguments["name"] not in self.records:
                raise StepError("not_found", "no such artifact")
            return self.records[arguments["name"]]
        if name == "record_publish":
            pr = {"number": 40, "url": "https://gh/pr/40", "branch": f"agentic-sdlc/{arguments['kind']}/x"}
            return {
                "fingerprint": arguments["fingerprint"],
                "kind": arguments["kind"],
                "pull_request": pr,
                "repository": "org/payments-sdlc-control",
            }
        if name == "record_status":
            pr = (
                {"state": "merged", "number": 40}
                if self.record_merged
                else {"state": "open", "number": 40, "url": "https://gh/pr/40"}
            )
            return {
                "fingerprint": arguments["fingerprint"],
                "repository": "org/payments-sdlc-control",
                "state": pr["state"],
                "pull_request": pr,
            }
        if name == "artifact_read":
            if arguments["name"] not in self.saved:
                raise StepError("not_found", "no such artifact")
            return {"name": arguments["name"], "content": self.saved[arguments["name"]]}
        raise AssertionError(name)

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls]


class FakeRuns:
    """The event gateway's /a2a as the stages see it: each request becomes a task; a task is followed later."""

    def __init__(self):
        self.sent: list[dict] = []
        self.reject = ""

    async def send(self, ctx, data, message_id):
        self.sent.append(data)
        if self.reject:
            return {
                "id": "t-x",
                "status": {"state": "TASK_STATE_REJECTED", "message": {"parts": [{"text": self.reject}]}},
            }
        return {"id": f"t-{len(self.sent)}", "status": {"state": "TASK_STATE_WORKING"}}

    async def get(self, ctx, task_id):
        result = {"status": "done", "repo": "org/payments", "pull_request": {"url": "https://gh/pr/11"}}
        artifact = {"artifactId": "a", "parts": [{"data": result}]}
        return {"id": task_id, "status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [artifact]}


@pytest.fixture
def world():
    script, mcp = Script(calls={}, design_findings=[], seen=[]), FakeMcp()
    mcp.runs = FakeRuns()
    kit = Kit(model=lambda: script, caller=mcp, toolset=lambda only=None: NoTools(), skill=skill, runs=mcp.runs)
    chat = LlmAgent(name="user_agent", model=script, instruction=INSTRUCTION, tools=build_workflows(kit))
    runner = InMemoryRunner(app=adk_app(chat))
    return script, mcp, runner


async def start(runner, state: dict | None = None):
    return await runner.session_service.create_session(
        app_name="user_agent", user_id="u1", state={EMAIL_KEY: "ada@example.test", **(state or {})}
    )


async def turn(runner, session, *, text: str | None = None, answer: tuple[str, str] | None = None) -> dict:
    """One message (text, or the answer to a pending request); returns pending requests and tool results."""
    if text is not None:
        message = types.Content(role="user", parts=[types.Part(text=text)])
    else:
        interrupt, value = answer
        response = types.FunctionResponse(id=interrupt, name="adk_request_input", response={"result": value})
        message = types.Content(role="user", parts=[types.Part(function_response=response)])
    out = {"requests": [], "results": {}}
    async for event in runner.run_async(user_id="u1", session_id=session.id, new_message=message):
        for part in event.content.parts if event.content else []:
            if part.function_call and part.function_call.name == "adk_request_input":
                out["requests"].append((part.function_call.id, part.function_call.args))
            if part.function_response and part.function_response.name != "adk_request_input":
                out["results"][part.function_response.name] = part.function_response.response
    return out


async def state_of(runner, session) -> dict:
    found = await runner.session_service.get_session(app_name="user_agent", user_id="u1", session_id=session.id)
    return dict(found.state)


FEATURES = ("features_and_stories", {"team": "payments", "brief": "Refunds take two weeks; payers want days."})


async def test_review_findings_are_chosen_by_the_user_and_reviewers_never_see_the_chat(world):
    script, mcp, runner = world
    script.calls[f"{SECRET} draft it"] = FEATURES
    major = {"severity": "major", "location": "Stories", "problem": "No refund limit.", "suggestion": "Add one."}
    script.design_findings = [[major]]
    session = await start(runner)

    first = await turn(runner, session, text=f"{SECRET} draft it")
    ((interrupt, request),) = first["requests"]
    assert request["payload"]["kind"] == "review_findings" and request["payload"]["round"] == 1
    finding = request["payload"]["findings"][0]
    assert (finding["id"], finding["reviewer"], finding["severity"]) == ("F1", "review-design", "major")

    done = await turn(runner, session, answer=(interrupt, "all, and keep it short"))
    result = done["results"]["features_and_stories"]
    assert result["status"] == "drafted" and result["document"] == "# Feature: Refunds (revised)"
    assert result["rounds"] == 2 and result["open_findings"] == []  # revised, then one clean round
    assert (await state_of(runner, session))[TEAM_KEY] == "payments"
    assert mcp.calls[0] == ("team_systems", {}, "payments")
    reviewer_requests = [texts for role, texts in script.seen if role.startswith("review")]
    assert len(reviewer_requests) == 14 and all(SECRET not in " ".join(t) for t in reviewer_requests)
    assert all(SECRET not in " ".join(texts) for role, texts in script.seen if role in ("drafter", "reviser"))
    reviser = next(texts for role, texts in script.seen if role == "reviser")
    assert "F1" in reviser[-1] and "keep it short" in reviser[-1]


async def test_a_clean_round_finishes_without_asking(world):
    script, _, runner = world
    script.calls["go"] = FEATURES
    session = await start(runner)
    done = await turn(runner, session, text="go")
    assert done["requests"] == [] and done["results"]["features_and_stories"]["rounds"] == 1


async def test_changing_the_chats_team_needs_confirmation(world):
    script, mcp, runner = world
    script.calls["go"] = FEATURES
    session = await start(runner, {TEAM_KEY: "platform"})
    ((interrupt, request),) = (await turn(runner, session, text="go"))["requests"]
    asked = {k: request["payload"][k] for k in ("kind", "from", "to")}
    assert asked == {"kind": "team_scope", "from": "platform", "to": "payments"}
    assert "Switch the chat to payments?" in request["payload"]["summary"]
    stopped = (await turn(runner, session, answer=(interrupt, "no")))["results"]["features_and_stories"]
    assert stopped["status"] == "stopped" and (await state_of(runner, session))[TEAM_KEY] == "platform"
    assert mcp.calls == [] and not any(role == "drafter" for role, _ in script.seen)


async def test_a_team_the_user_is_not_in_is_refused_and_the_scope_restored(world):
    script, _, runner = world
    script.calls["go"] = ("features_and_stories", {"team": "risk", "brief": "x"})
    session = await start(runner)
    result = (await turn(runner, session, text="go"))["results"]["features_and_stories"]
    assert result["code"] == "forbidden"
    assert (await state_of(runner, session)).get(TEAM_KEY) is None  # the scope is restored
    assert not any(role == "drafter" for role, _ in script.seen)


async def test_a_design_from_jira_starts_only_from_an_approved_feature(world):
    script, mcp, runner = world
    script.calls["design PAY-1"] = ("design_specification", {"team": "payments", "jira_key": "PAY-1"})
    session = await start(runner)
    refused = (await turn(runner, session, text="design PAY-1"))["results"]["design_specification"]
    assert refused["code"] == "not_approved" and not any(role == "drafter" for role, _ in script.seen)

    mcp.approved = True  # no Jira status is required (2026-11-25)
    done = (await turn(runner, session, text="design PAY-1"))["results"]["design_specification"]
    assert done["status"] == "drafted" and done["control_id"] == "F-20261125-refunds"
    assert done["repositories"] == ["org/payments"]  # the team's default
    drafter = next(texts for role, texts in script.seen if role == "drafter")
    assert "# Feature: Refunds" in drafter[-1]


async def test_a_design_from_the_users_own_feature_checks_nothing(world):
    script, mcp, runner = world
    script.calls["design mine"] = ("design_specification", {"team": "payments", "feature": "# My feature"})
    session = await start(runner)
    done = (await turn(runner, session, text="design mine"))["results"]["design_specification"]
    assert done["status"] == "drafted" and mcp.names() == ["team_systems", "team_context"]


DESIGN = """# Design

| | |
|---|---|
| Knowledge tags | payments-code, elsewhere |
| Status | Draft |
"""


async def test_a_design_is_committed_on_the_users_yes_and_linked_to_the_jira_feature(world):
    script, mcp, runner = world
    script.calls["hand it off"] = (
        "hand_off_design",
        {"team": "payments", "content": DESIGN, "control_id": "F-20261125-refunds"},
    )
    session = await start(runner)
    ((interrupt, request),) = (await turn(runner, session, text="hand it off"))["requests"]
    assert request["payload"]["kind"] == "artifact_approval" and "control_publish" not in mcp.names()
    done = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["hand_off_design"]
    assert done["status"] == "committed" and done["jira_feature_linked"] == "PAY-1"
    assert done["branch"] == "agentic-sdlc/feature/F-20261125-refunds"
    publish = next(args for name, args, _ in mcp.calls if name == "control_publish")
    assert publish["kind"] == "design" and publish["control_id"] == "F-20261125-refunds"
    assert publish["knowledge_tags"] == ["elsewhere", "payments-code"]  # from the design's row (DEC-0022)
    assert done["knowledge_tags"] == ["payments-code"] and done["knowledge_tags_dropped"] == ["elsewhere"]
    ((interrupt, _),) = (await turn(runner, session, text="hand it off"))["requests"]
    stopped = (await turn(runner, session, answer=(interrupt, "no")))["results"]["hand_off_design"]
    assert stopped["code"] == "not_approved" and mcp.names().count("control_publish") == 1


async def test_the_mcp_caller_sends_the_sessions_user_and_team_and_maps_refusals():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = json.loads(request.content)["params"]["name"]
        if name == "control_status":
            body = {"error": "not_approved", "message": "merge it first"}
            content = [{"type": "text", "text": json.dumps(body)}]
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": content, "isError": True}}
            )
        content = [{"type": "text", "text": json.dumps({"ok": True})}]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": content}})

    class Ctx:
        class session:  # noqa: N801
            user_id = "1001"

        state = {EMAIL_KEY: "ada@example.test", TEAM_KEY: "payments"}

    caller = McpCaller("http://mcp/mcp", None, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await caller.call(Ctx, "team_systems") == {"ok": True}
    headers = seen[0].headers
    assert (headers["x-sdlc-user-id"], headers["x-sdlc-team"], headers["mcp-name"]) == (
        "1001",
        "payments",
        "team_systems",
    )
    with pytest.raises(StepError) as refused:
        await caller.call(Ctx, "control_status", {"control_id": "F-1"})
    assert refused.value.code == "not_approved"


def test_reviewers_use_their_own_model_and_the_drafters_the_main_one():
    from google.adk.agents import LlmAgent as Agent

    main, fast = Script(calls={}, design_findings=[], seen=[]), Script(calls={}, design_findings=[], seen=[])
    kit = Kit(
        model=lambda: main,
        caller=FakeMcp(),
        toolset=lambda only=None: NoTools(),
        skill=skill,
        review_model=lambda: fast,
    )
    features = next(w for w in build_workflows(kit) if w.name == "features_and_stories")
    review = next(n for n in features.graph.nodes if n.name == "features_review")
    agents = {n.name: n.model for n in review.graph.nodes if isinstance(n, Agent)}
    assert agents["features_review_reviser"] is main
    assert all(model is fast for name, model in agents.items() if name.startswith("review_"))


def test_the_drafter_has_a_reading_budget():
    from user_agent.workflows import READ_LIMITS, reading_budget

    class Tool:
        def __init__(self, name):
            self.name = name

    class Ctx:
        state: dict = {}

    check = reading_budget("reads")
    for _ in range(READ_LIMITS["repo_read_file"]):
        assert check(Tool("repo_read_file"), {}, Ctx) is None
    refused = check(Tool("repo_read_file"), {}, Ctx)
    assert refused["error"] == "read_limit" and "write the draft" in refused["message"]
    assert check(Tool("knowledge_search"), {}, Ctx) is None  # searches are not counted
    assert check(Tool("repo_list"), {}, Ctx) is None


PUBLISH = (
    "publish_feature",
    {
        "team": "payments",
        "content": "# Feature: Refunds",
        "summary": "Refunds",
        "feature": {"summary": "Refunds", "description": "Faster refunds", "estimate": "M"},
        "stories": [{"summary": "As a payer, I want a refund", "description": "Given...", "story_points": 3}],
        "epic": {"summary": "Payments 2027 (new)", "description": "This year's payments work."},
    },
)


async def test_the_user_approves_the_feature_and_its_epic_then_branches_and_jira_follow(world):
    script, mcp, runner = world
    script.calls["add it to Jira"] = PUBLISH
    session = await start(runner)
    ((interrupt, request),) = (await turn(runner, session, text="add it to Jira"))["requests"]
    payload = request["payload"]
    assert payload["kind"] == "feature_approval" and payload["epics"][0]["key"] == "PAY-5"
    assert payload["proposed_epic"]["summary"] == "Payments 2027 (new)" and payload["stories"][0]["story_points"] == 3
    assert mcp.names() == ["team_systems", "team_context", "jira_search"]  # nothing written before the approval
    assert mcp.calls[-1][1] == {"issue_type": "Epic", "open_only": True}

    done = (await turn(runner, session, answer=(interrupt, {"approve": True, "epic": "PAY-5"})))["results"]
    result = done["publish_feature"]
    assert result["status"] == "done" and result["branch"] == "agentic-sdlc/feature/F-20261126-refunds"
    assert result["epic"]["key"] == "PAY-5" and result["target_repositories"] == ["org/payments"]
    assert mcp.names()[3:] == ["feature_open", "jira_create_feature", "feature_targets"]
    created = next(args for name, args, _ in mcp.calls if name == "jira_create_feature")
    assert created["epic"] == {"key": "PAY-5"} and created["stories"][0]["story_points"] == 3


async def test_the_proposed_epic_is_created_only_on_the_users_yes(world):
    script, mcp, runner = world
    script.calls["add it to Jira"] = PUBLISH
    session = await start(runner)
    ((interrupt, _),) = (await turn(runner, session, text="add it to Jira"))["requests"]
    await turn(runner, session, answer=(interrupt, {"approve": True, "create_epic": True}))
    created = next(args for name, args, _ in mcp.calls if name == "jira_create_feature")
    assert created["epic"] == {
        "summary": "Payments 2027 (new)",
        "description": "This year's payments work.",
        "create": True,
    }


async def test_rejecting_or_no_epic_writes_nothing(world):
    script, mcp, runner = world
    name, args = PUBLISH
    script.calls["add it to Jira"] = PUBLISH
    script.calls["no epic"] = (name, {**args, "epic": {}})
    session = await start(runner)
    ((interrupt, _),) = (await turn(runner, session, text="add it to Jira"))["requests"]
    stopped = (await turn(runner, session, answer=(interrupt, {"approve": False})))["results"]["publish_feature"]
    assert stopped["code"] == "not_approved"
    ((interrupt, _),) = (await turn(runner, session, text="no epic"))["requests"]
    stopped = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["publish_feature"]
    assert stopped["code"] == "no_epic"
    assert not {"feature_open", "jira_create_feature"} & set(mcp.names())


async def test_a_jira_refusal_keeps_the_feature_and_a_retry_by_control_id_asks_nothing(world):
    script, mcp, runner = world
    name, args = PUBLISH
    script.calls["add it to Jira"] = PUBLISH
    script.calls["retry"] = (name, {**args, "control_id": "F-20261126-refunds", "epic": {"key": "PAY-5"}})
    mcp.jira_refuses = True
    session = await start(runner)
    ((interrupt, _),) = (await turn(runner, session, text="add it to Jira"))["requests"]
    stopped = (await turn(runner, session, answer=(interrupt, {"approve": True, "epic": "PAY-5"})))["results"]
    assert stopped["publish_feature"]["control_id"] == "F-20261126-refunds"
    assert "control_id F-20261126-refunds" in stopped["publish_feature"]["next"]

    mcp.jira_refuses = False
    done = await turn(runner, session, text="retry")
    assert done["requests"] == [] and done["results"]["publish_feature"]["status"] == "done"
    opened = [args for name, args, _ in mcp.calls if name == "feature_open"]
    assert opened[-1] == {"control_id": "F-20261126-refunds"}  # reused, not opened again


async def test_a_design_hand_off_needs_its_opened_feature(world):
    script, mcp, runner = world
    script.calls["hand it off"] = ("hand_off_design", {"team": "payments", "content": "# Design"})
    session = await start(runner)
    stopped = (await turn(runner, session, text="hand it off"))["results"]["hand_off_design"]
    assert stopped["code"] == "no_feature" and "control_publish" not in mcp.names()


# The implementation plan with the user, and the feature's pull request (DEC-0018) ---------------------------------

ID = "F-20261125-refunds"


async def test_a_plan_is_drafted_only_from_an_approved_design_and_reviewed_by_the_readiness_reviewer(world):
    script, mcp, runner = world
    script.calls["plan it"] = ("implementation_plan", {"team": "payments", "control_id": ID})
    session = await start(runner)
    refused = (await turn(runner, session, text="plan it"))["results"]["implementation_plan"]
    assert refused["code"] == "not_approved" and not any(role == "drafter" for role, _ in script.seen)
    mcp.approved = True
    done = (await turn(runner, session, text="plan it"))["results"]["implementation_plan"]
    assert done["status"] == "drafted" and done["repo"] == "org/payments" and done["rounds"] == 1
    drafter = next(texts for role, texts in script.seen if role == "drafter")
    assert "# Design: Refunds" in drafter[-1] and "PAY-2" in drafter[-1]
    reviewers = [texts for role, texts in script.seen if role.startswith("review")]
    assert len(reviewers) == 1  # one fresh-context reviewer (review-readiness)
    mcp.plan_approved = mcp.feature_merged = True
    again = (await turn(runner, session, text="plan it"))["results"]["implementation_plan"]
    assert again["code"] == "already_done"


async def test_a_plan_is_committed_on_the_users_yes(world):
    script, mcp, runner = world
    script.calls["propose it"] = (
        "hand_off_plan",
        {"team": "payments", "control_id": ID, "repo": "org/payments", "content": "# Plan"},
    )
    session = await start(runner)
    ((interrupt, request),) = (await turn(runner, session, text="propose it"))["requests"]
    assert request["payload"]["kind"] == "artifact_approval" and "org/payments" in request["message"]
    assert "plan_publish" not in mcp.names()
    done = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["hand_off_plan"]
    assert done["status"] == "committed" and done["branch"] == f"agentic-sdlc/feature/{ID}"
    assert "finalize_feature" in done["next"] and mcp.names().count("plan_publish") == 1


async def test_the_feature_pull_request_waits_for_a_persons_merge(world):
    script, mcp, runner = world
    script.calls["it is final"] = ("finalize_feature", {"team": "payments", "control_id": ID, "description": "Why."})
    session = await start(runner)
    ((interrupt, request),) = (await turn(runner, session, text="it is final"))["requests"]
    assert request["payload"]["kind"] == "merge_wait" and request["payload"]["pull_request"]["pull_request"] == 4
    finalize = next(args for name, args, _ in mcp.calls if name == "feature_finalize")
    assert finalize == {"control_id": ID, "description": "Why."}
    ((interrupt, request),) = (await turn(runner, session, answer=(interrupt, "merged")))["requests"]
    assert "It is not approved yet" in request["message"]  # not merged yet: back to waiting
    mcp.feature_merged = True
    done = (await turn(runner, session, answer=(interrupt, "merged")))["results"]["finalize_feature"]
    assert done["status"] == "approved" and done["approved_by"] == "grace"
    assert mcp.names().count("feature_finalize") == 1
    assert done["implementation"]["status"] == "requested"  # the implementation follows the merge
    assert mcp.runs.sent == [{"skill": "implement", "repository": "org/payments-sdlc-control", "number": 4}]


# Runs of ci_workflow_agent, requested over A2A (DEC-0018) ----------------------------------------------------------


async def test_an_implementation_is_requested_only_for_a_merged_feature_and_reported_later(world):
    script, mcp, runner = world
    runs = mcp.runs
    script.calls["implement it"] = ("request_implementation", {"team": "payments", "control_id": ID})
    script.calls["how is it going"] = ("run_status", {})
    session = await start(runner)
    early = (await turn(runner, session, text="implement it"))["results"]["request_implementation"]
    assert early["code"] == "not_merged" and not runs.sent
    mcp.feature_merged = True
    asked = (await turn(runner, session, text="implement it"))["results"]["request_implementation"]
    assert asked["status"] == "requested" and asked["task_id"] == "t-1"
    assert runs.sent == [{"skill": "implement", "repository": "org/payments-sdlc-control", "number": 4}]
    assert (await state_of(runner, session))["sdlc_runs"][0]["task_id"] == "t-1"
    status = (await turn(runner, session, text="how is it going"))["results"]["run_status"]
    (request,) = status["requests"]
    assert request["state"] == "completed" and request["runs"][0]["pull_request"]["url"] == "https://gh/pr/11"


async def test_feedback_and_reviews_send_only_the_subject_and_the_users_words(world):
    script, mcp, runner = world
    runs = mcp.runs
    mcp.feature_merged = True
    script.calls["revise it"] = (
        "revise_implementation",
        {"team": "payments", "control_id": ID, "repo": "org/payments", "feedback": "Rename refund()."},
    )
    script.calls["review it"] = ("request_reviews", {"team": "payments", "repository": "org/payments", "number": 11})
    session = await start(runner)
    await turn(runner, session, text=f"{SECRET} brainstorm first")
    revised = (await turn(runner, session, text="revise it"))["results"]["revise_implementation"]
    reviewed = (await turn(runner, session, text="review it"))["results"]["request_reviews"]
    assert revised["status"] == reviewed["status"] == "requested"
    token = runs.sent[0].pop("revision")
    assert re.match(r"^rv-[0-9a-f]{24}$", token)  # each revision a person asks for is its own run (DEC-0021)
    assert runs.sent == [
        {
            "skill": "implement",
            "repository": "org/payments-sdlc-control",
            "number": 4,
            "repo": "org/payments",
            "feedback": "Rename refund().",
        },
        {"skill": "review", "repository": "org/payments", "number": 11},
    ]
    assert SECRET not in json.dumps(runs.sent)  # nothing else of the chat leaves it


async def test_a_rejected_request_says_why(world):
    script, mcp, runner = world
    mcp.runs.reject = "forbidden: org/elsewhere is not a repository of one of your teams"
    script.calls["review it"] = ("request_reviews", {"team": "payments", "repository": "org/elsewhere", "number": 1})
    session = await start(runner)
    stopped = (await turn(runner, session, text="review it"))["results"]["request_reviews"]
    assert stopped["code"] == "rejected" and "not a repository" in stopped["reason"]


async def test_the_chat_returns_to_broad_search_or_takes_a_team_only_after_the_user_confirms(world):
    """set_team_scope (DEC-0020, FR-KNOW-004): `none` clears the team and its context; a team is checked and its
    context fetched; nothing changes on a no."""
    script, mcp, runner = world
    from user_agent.team import CONTEXT_KEY

    script.calls["back to broad"] = ("set_team_scope", {"team": "none"})
    script.calls["work for payments"] = ("set_team_scope", {"team": "payments"})
    session = await start(runner, {TEAM_KEY: "payments"})
    ((interrupt, request),) = (await turn(runner, session, text="back to broad"))["requests"]
    assert request["payload"]["kind"] == "team_scope" and request["payload"]["to"] == "broad search"
    assert "broad search" in request["payload"]["summary"]
    done = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["set_team_scope"]
    state = await state_of(runner, session)
    assert done["scope"] == "broad search" and not state.get(TEAM_KEY) and not state.get(CONTEXT_KEY)

    ((interrupt, request),) = (await turn(runner, session, text="work for payments"))["requests"]
    assert request["payload"]["from"] == "broad search" and request["payload"]["to"] == "payments"
    done = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["set_team_scope"]
    state = await state_of(runner, session)
    assert done["team"] == "payments" and state[TEAM_KEY] == "payments" and state[CONTEXT_KEY]["team"] == "payments"

    ((interrupt, _),) = (await turn(runner, session, text="back to broad"))["requests"]
    kept = (await turn(runner, session, answer=(interrupt, "no")))["results"]["set_team_scope"]
    assert kept["status"] == "stopped" and (await state_of(runner, session))[TEAM_KEY] == "payments"


# Incident and bug records (DEC-0030) ------------------------------------------------------------------------------

FP = "alert-payments-api-1a2b3c4d"


async def test_a_record_is_confirmed_in_chat_then_published_as_a_pull_request(world):
    script, mcp, runner = world
    mcp.records[FP] = {
        "name": FP,
        "team": "payments",
        "kind": "incident",
        "state": "open",
        "title": "Refunds fail with 5xx",
        "content": "---\nfingerprint: x\n---\n# Incident: Refunds fail with 5xx\n\nA bad deploy.",
    }
    script.calls["confirm it"] = ("confirm_record", {"team": "payments", "fingerprint": FP, "kind": "bug"})
    script.calls["confirm the other"] = ("confirm_record", {"team": "payments", "fingerprint": "job-x-00000000"})
    session = await start(runner)
    ((interrupt, request),) = (await turn(runner, session, text="confirm it"))["requests"]
    payload = request["payload"]
    assert payload["kind"] == "record_confirmation" and payload["fingerprint"] == FP
    assert "Confirm the bug “Refunds fail with 5xx” for team payments" in payload["summary"]
    assert payload["document"]["preview"].startswith("# Incident: Refunds fail with 5xx")  # no front matter
    done = (await turn(runner, session, answer=(interrupt, "yes")))["results"]["confirm_record"]
    assert done["status"] == "published" and done["pull_request"]["number"] == 40 and done["kind"] == "bug"
    published = next(args for name, args, _ in mcp.calls if name == "record_publish")
    assert published == {"fingerprint": FP, "kind": "bug"}  # the text and title stay the record's own
    ((interrupt, _),) = (await turn(runner, session, text="confirm it"))["requests"]
    stopped = (await turn(runner, session, answer=(interrupt, "no")))["results"]["confirm_record"]
    assert stopped["code"] == "not_approved" and mcp.names().count("record_publish") == 1
    missing = (await turn(runner, session, text="confirm the other"))["results"]["confirm_record"]
    assert missing["code"] == "not_found"
    mcp.records[FP] |= {"state": "confirmed", "jira": "PAY-77"}
    already = (await turn(runner, session, text="confirm it"))["results"]["confirm_record"]
    assert already["code"] == "already_done" and "PAY-77" in already["reason"]


async def test_the_records_jira_issue_is_requested_only_after_the_merge(world):
    script, mcp, runner = world
    script.calls["write its issue"] = ("request_record_issue", {"team": "payments", "fingerprint": FP})
    session = await start(runner)
    early = (await turn(runner, session, text="write its issue"))["results"]["request_record_issue"]
    assert early["code"] == "not_merged" and "https://gh/pr/40" in early["reason"] and not mcp.runs.sent
    mcp.record_merged = True
    asked = (await turn(runner, session, text="write its issue"))["results"]["request_record_issue"]
    assert asked["status"] == "requested" and asked["skill"] == "confirm"
    assert mcp.runs.sent == [{"skill": "confirm", "repository": "org/payments-sdlc-control", "number": 40}]
