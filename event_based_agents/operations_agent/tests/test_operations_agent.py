"""operations_agent's workflows end to end in ADK, with a scripted model and a faked event_agent_mcp (FR-SDLC-008 to
FR-SDLC-010, DEC-0030): a run follows its session's state, reads the declared service or job, lets one analyst
diagnose it, and writes the record, the commit comment and the Jira comment from what the analyst answered; a merged
record gets its Jira issue with no model step."""

import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.base_toolset import BaseToolset
from google.genai import types
from operations_agent import NAME
from operations_agent.__main__ import main
from operations_agent.agent import skill
from operations_agent.runtime import EventRunApp, Refused, adk_app
from operations_agent.workflows import Kit, build_root, comparison_table, when, window_stats
from sdlc_adk import StepError, reading_budget
from sdlc_adk.event_runs import EVENT, INPUTS, RUN, SUBSCRIPTION, SYSTEM_USER, TEAM, WORKFLOW, mcp_headers

pytestmark = pytest.mark.anyio
EVENT_TEXT = "SECRET-EVENT-PAYLOAD"
FP = "alert-sdlc-ui-5xx-ratio-1a2b3c4d"
ROLES = {
    "# Operations: triage an alert": "alert_triage",
    "# Operations: summarise a closed alert": "alert_closed",
    "# Operations: check a deployment": "deployment_check",
    "# Operations: a rollout that failed": "deployment_failed",
    "# Operations: a job execution that failed": "job_failure",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Script(BaseLlm):
    """Answers by role, recognised from the skill in the system instruction."""

    model: str = "script"
    answers: dict = {}
    seen: list[tuple[str, str]] = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator:
        instruction = str(llm_request.config.system_instruction or "")
        role = next((r for heading, r in ROLES.items() if heading in instruction), "unknown")
        text = " ".join(p.text for c in llm_request.contents for p in c.parts or [] if p.text)
        self.seen.append((role, text))
        answer = self.answers.get(role)
        reply = answer if isinstance(answer, str) else json.dumps(answer or {})
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=reply)]))


class NoTools(BaseToolset):
    async def get_tools(self, readonly_context=None):
        return []


def ago(minutes: int) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeMcp:
    def __init__(self):
        self.calls: list[tuple[str, dict, dict]] = []
        self.jira: str | None = None
        self.refuse_comment: str | None = None
        self.revisions = [
            {"name": "sdlc-ui-00024-abc", "created": ago(30), "commit": "b6a743fe8652", "ready": True},
            {"name": "sdlc-ui-00023-pcl", "created": ago(600), "commit": "7677039fbe7e", "ready": True},
        ]

    async def call(self, ctx: Any, name: str, arguments: dict | None = None) -> dict:
        arguments = arguments or {}
        self.calls.append((name, arguments, mcp_headers(ctx.state, None)))
        if name == "ops_metrics":
            before = bool(arguments.get("end"))
            totals = {"requests": 1000, "errors_5xx": 2 if before else 90, "error_ratio": 0.002 if before else 0.09}
            return {"name": "sdlc-ui", "totals": totals, "points": [{"at": "t", "p95_ms": 300.0 if before else 900.0}]}
        if name == "ops_logs":
            return {"entries": [{"severity": "ERROR", "message": "KeyError: 'amount'"}]}
        if name == "ops_revisions":
            return {"name": "sdlc-ui", "revisions": self.revisions}
        if name == "ops_executions":
            return {"executions": [{"name": "ingest-x7", "outcome": "failed"}]}
        if name == "incident_record":
            source = arguments["source"]
            return {
                "fingerprint": f"{source}-x-1a2b3c4d",
                "artifact": f"{source}-x-1a2b3c4d",
                "version": "v1",
                "created": True,
                "occurrences": 2,
                "kind": arguments.get("kind", "incident"),
                "state": "confirmed" if self.jira else "open",
                "jira": self.jira,
            }
        if name == "incident_jira":
            key = self.jira or "OPS-7"
            how = "commented" if arguments.get("comment") else "created"
            return {
                "fingerprint": arguments["fingerprint"],
                "key": key,
                "url": f"https://jira/{key}",
                "how": how,
                "kind": "incident",
                "pull_request": 31,
            }
        if name == "commit_comment":
            if self.refuse_comment:
                raise StepError(self.refuse_comment, "sdlc-ui declares no source_repo to report to")
            return {
                "repo": "org/sdlc",
                "commit": "b6a743fe8652aa",
                "url": "https://gh/c/1",
                "pull_request": {"number": 40, "url": "https://gh/pr/40#c"},
            }
        raise AssertionError(f"unexpected tool {name}")

    def named(self, name: str) -> list[dict]:
        return [args for n, args, _ in self.calls if n == name]


@pytest.fixture
def world():
    script, mcp = Script(answers={}, seen=[]), FakeMcp()
    kit = Kit(model=lambda: script, caller=mcp, toolset=lambda only=None: NoTools(), skill=skill)
    return script, mcp, InMemoryRunner(app=adk_app(build_root(kit)))


async def run(runner, workflow: str, inputs: dict, message: dict | None = None) -> dict:
    subscription = f"ops_{workflow}"
    state = {
        TEAM: "sdlc-platform",
        SUBSCRIPTION: subscription,
        RUN: f"d-1:{subscription}",
        WORKFLOW: workflow,
        INPUTS: inputs,
        EVENT: {"event_source": "google_cloud", "delivery_id": "d-1", "subject": "sdlc-ui"},
    }
    session = await runner.session_service.create_session(app_name="operations_agent", user_id=SYSTEM_USER, state=state)
    text = json.dumps(message or {"workflow": workflow, "inputs": inputs, "event": {"note": EVENT_TEXT}})
    outputs = []
    async for event in runner.run_async(
        user_id=SYSTEM_USER,
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part(text=text)]),
    ):
        if event.author == "operations_agent" and getattr(event, "output", None) is not None:
            outputs.append(event.output)
    return outputs[-1]


ALERT = {
    "project": "dev-proj",
    "service": "sdlc-ui",
    "policy": "5xx ratio",
    "incident_id": "0.abc",
    "started_at": "1765000000",
}
TRIAGE = {
    "kind": "incident",
    "title": "sdlc-ui returns 5xx on /api/chats",
    "summary": "Agent Runtime refuses sessions.list; the BFF answers 502.",
    "impact": "Chat list fails for 1 in 8 loads.",
    "evidence": ["ops_logs 10:02 403 aiplatform.sessions.list", 42, ""],
    "suspected_change": "",
    "links": ["https://console.cloud.google.com/run", "javascript:alert(1)"],
}


async def test_an_alert_is_triaged_into_the_teams_record(world):
    script, mcp, runner = world
    script.answers = {"alert_triage": TRIAGE}
    result = await run(runner, "alert_triage", ALERT)
    assert result["status"] == "done" and result["record"]["fingerprint"] == "alert-x-1a2b3c4d"
    assert result["issue"] is None and result["jira"] is None
    reads = [n for n, _, _ in mcp.calls if n.startswith("ops_")]
    assert reads == ["ops_metrics", "ops_logs", "ops_revisions"]
    (record,) = mcp.named("incident_record")
    assert record["source"] == "alert" and record["policy"] == "5xx ratio" and record["service"] == "sdlc-ui"
    assert record["project"] == "dev-proj" and record["title"] == TRIAGE["title"] and record["kind"] == "incident"
    assert record["evidence"] == ["ops_logs 10:02 403 aiplatform.sessions.list"]
    assert record["links"] == ["https://console.cloud.google.com/run"] and "suspected_change" not in record
    assert not mcp.named("incident_jira")
    ((role, brief),) = script.seen
    assert role == "alert_triage" and "KeyError" in brief and "5xx ratio" in brief and EVENT_TEXT not in brief
    _, _, headers = mcp.calls[0]
    assert headers["X-SDLC-Subscription"] == "ops_alert_triage" and headers["X-SDLC-Team"] == "sdlc-platform"


async def test_a_new_occurrence_of_a_confirmed_record_is_added_to_its_jira_issue(world):
    script, mcp, runner = world
    script.answers = {"alert_triage": TRIAGE}
    mcp.jira = "OPS-7"
    result = await run(runner, "alert_triage", ALERT)
    (comment,) = mcp.named("incident_jira")
    assert comment["fingerprint"] == "alert-x-1a2b3c4d" and "A new occurrence (2 so far)" in comment["comment"]
    assert TRIAGE["summary"] in comment["comment"]
    assert result["jira"] == "OPS-7" and result["issue"]["how"] == "commented"


async def test_an_analyst_without_an_answer_still_leaves_a_record(world):
    script, mcp, runner = world
    script.answers = {"alert_triage": "I could not decide."}
    inputs = {"service": "sdlc-ui", "condition": "5xx above 5%"}
    result = await run(runner, "alert_triage", inputs)
    (record,) = mcp.named("incident_record")
    assert record["policy"] == "5xx above 5%" and record["title"] == "Alert on sdlc-ui"
    assert result["status"] == "done" and result["summary"] == ""


async def test_a_job_alert_reads_executions_and_logs(world):
    script, mcp, runner = world
    script.answers = {"alert_triage": TRIAGE}
    await run(runner, "alert_triage", {"job": "knowledge-ingest", "policy": "job failures"})
    assert [n for n, _, _ in mcp.calls if n.startswith("ops_")] == ["ops_executions", "ops_logs"]
    assert mcp.named("incident_record")[0]["job"] == "knowledge-ingest"


async def test_a_closed_alert_gets_its_post_incident_summary(world):
    script, mcp, runner = world
    script.answers = {"alert_closed": {"title": "5xx on sdlc-ui", "closing_summary": "Recovered after 12 minutes."}}
    mcp.jira = "OPS-7"
    started = str(int((datetime.now(UTC) - timedelta(minutes=40)).timestamp()))
    result = await run(runner, "alert_closed", {**ALERT, "started_at": started, "ended_at": "1765000700"})
    (metrics,) = mcp.named("ops_metrics")
    assert 60 <= metrics["minutes"] <= 80
    (record,) = mcp.named("incident_record")
    assert record["closing_summary"] == "Recovered after 12 minutes." and record["note"] == "closed 1765000700"
    (comment,) = mcp.named("incident_jira")
    assert comment["comment"] == "Post-incident summary: Recovered after 12 minutes."
    assert result["summary"] == "Recovered after 12 minutes."


DEPLOY = {"project": "dev-proj", "service": "sdlc-ui", "revision": "sdlc-ui-00024-abc"}


async def test_a_healthy_deployment_is_reported_on_its_commit_only(world):
    script, mcp, runner = world
    script.answers = {
        "deployment_check": {"outcome": "healthy", "title": "fine", "summary": "No change.", "evidence": ["5xx flat"]}
    }
    result = await run(runner, "deployment_check", DEPLOY)
    after, before = mcp.named("ops_metrics")
    assert 29 <= after["minutes"] <= 31 and "end" not in after
    assert before["minutes"] == after["minutes"] and before["end"].endswith("Z")
    (logs,) = mcp.named("ops_logs")
    assert logs["revision"] == "sdlc-ui-00024-abc" and logs["severity"] == "ERROR"
    (comment,) = mcp.named("commit_comment")
    assert comment["revision"] == "sdlc-ui-00024-abc" and comment["body"].startswith("**Deployment check: healthy.**")
    assert "| 5xx responses | 2 (0.20%) | 90 (9.00%) |" in comment["body"] and "- 5xx flat" in comment["body"]
    assert not mcp.named("incident_record")
    assert result["outcome"] == "healthy" and result["comment"]["pull_request"]["number"] == 40
    ((_, brief),) = script.seen
    assert "b6a743fe8652" in brief and '"error_ratio": 0.09' in brief


async def test_a_deployment_that_got_worse_becomes_a_bug_record(world):
    script, mcp, runner = world
    script.answers = {
        "deployment_check": {
            "outcome": "degraded",
            "title": "5xx after sdlc-ui-00024",
            "summary": "5xx rose to 9%.",
            "suspected_change": "b6a743fe8652",
        }
    }
    result = await run(runner, "deployment_check", DEPLOY)
    (record,) = mcp.named("incident_record")
    assert record["source"] == "deployment" and record["kind"] == "bug" and record["title"] == "5xx after sdlc-ui-00024"
    assert "| Requests |" in record["impact"] and record["note"] == "revision sdlc-ui-00024-abc"
    assert result["outcome"] == "degraded" and result["record"]["kind"] == "bug"


async def test_an_unknown_revision_stops_the_check_without_writes(world):
    script, mcp, runner = world
    result = await run(runner, "deployment_check", {**DEPLOY, "revision": "sdlc-ui-00099-zzz"})
    assert result == {
        "status": "stopped",
        "code": "not_found",
        "reason": "sdlc-ui-00099-zzz is not one of sdlc-ui's recent revisions",
    }
    assert [n for n, _, _ in mcp.calls] == ["ops_revisions"] and not script.seen


async def test_a_failed_rollout_is_recorded_even_when_its_commit_cannot_be_commented(world):
    script, mcp, runner = world
    script.answers = {"deployment_failed": {"title": "sdlc-ui 00024 never ready", "summary": "Port 8080 unbound."}}
    mcp.refuse_comment = "constraint_denied"
    result = await run(runner, "deployment_failed", DEPLOY)
    (logs,) = mcp.named("ops_logs")
    assert logs["severity"] == "WARNING" and logs["revision"] == "sdlc-ui-00024-abc"
    (record,) = mcp.named("incident_record")
    assert record["source"] == "rollout" and record["kind"] == "bug"
    assert result["status"] == "done" and result["comment"]["posted"] is False
    assert "source_repo" in result["comment"]["reason"]


async def test_a_failed_job_execution_is_recorded(world):
    script, mcp, runner = world
    script.answers = {"job_failure": {"title": "ingest fails on empty spaces", "summary": "KeyError on 'amount'."}}
    result = await run(runner, "job_failure", {"job": "knowledge-ingest", "execution": "ingest-x7"})
    (logs,) = mcp.named("ops_logs")
    assert logs["execution"] == "ingest-x7" and logs["job"] == "knowledge-ingest"
    (record,) = mcp.named("incident_record")
    assert record["source"] == "job" and record["kind"] == "bug" and record["note"] == "execution ingest-x7"
    assert result["status"] == "done" and not mcp.named("commit_comment")


async def test_a_merged_record_gets_its_jira_issue_without_a_model(world):
    script, mcp, runner = world
    result = await run(runner, "incident_confirm", {"kind": "incident", "fingerprint": FP})
    assert mcp.named("incident_jira") == [{"fingerprint": FP}] and not script.seen
    assert result["status"] == "done" and result["jira"] == "OPS-7" and result["issue"]["how"] == "created"


async def test_the_run_follows_its_state_not_its_message(world):
    script, mcp, runner = world
    message = {"workflow": "incident_confirm", "inputs": {"fingerprint": FP}}
    result = await run(runner, "rollback", {"service": "sdlc-ui"}, message=message)
    assert result["code"] == "invalid_run" and not mcp.calls
    result = await run(runner, "alert_triage", {"policy": "no target"}, message=message)
    assert result["code"] == "invalid_run" and not mcp.calls


def test_times_window_stats_and_the_comparison():
    assert when("1765000000") == datetime.fromtimestamp(1765000000, UTC)
    assert when("2026-12-06T10:00:00.5Z") == datetime(2026, 12, 6, 10, 0, 0, 500000, UTC)
    assert when("") is None and when("yesterday") is None
    stats = window_stats({"totals": {"requests": 10, "errors_5xx": 1, "error_ratio": 0.1}, "points": [{"p95_ms": 5}]})
    assert stats == {"requests": 10, "errors_5xx": 1, "error_ratio": 0.1, "p95_ms_max": 5}
    empty = window_stats({})
    assert "| Highest p95 latency | 5 ms | - |" in comparison_table(stats, empty)


def test_the_reading_budget_refuses_reads_beyond_it():
    check = reading_budget("reads", {"ops_logs": 1})
    ctx = SimpleNamespace(state={})
    logs, other = SimpleNamespace(name="ops_logs"), SimpleNamespace(name="incident_record")
    assert check(logs, {}, ctx) is None and check(other, {}, ctx) is None
    assert check(logs, {}, ctx)["error"] == "read_limit" and ctx.state["reads"] == {"ops_logs": 1}


async def test_the_runtime_takes_only_runs_of_the_system_user():
    app = EventRunApp.__new__(EventRunApp)
    good = {TEAM: "sdlc-platform", SUBSCRIPTION: "ops_alert_triage", RUN: "r", WORKFLOW: "alert_triage"}
    with pytest.raises(Refused, match="belong to the user system"):
        await app.async_create_session(user_id="ada", state=good)
    with pytest.raises(Refused, match="state may hold only"):
        await app.async_create_session(user_id=SYSTEM_USER, state={**good, "sdlc_user_email": "x"})


def test_main_says_where_it_runs():
    assert NAME == "operations_agent" and main() == 0
