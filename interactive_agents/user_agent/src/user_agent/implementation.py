"""The implementation plan with the user, and the feature's pull request into main (DEC-0018, FR-SDLC-006).

Stages after `hand_off_design`, like the others: drafts stay the user's own until the user approves them in chat,
and the one approval by a person is the merge of the feature's pull request, checked by user_agent_mcp.

- `implementation_plan`: for one target repository, from the design approved on the feature's branch and its stories,
  drafts `plan-<repo>.md` with the implementation-plan skill and runs the fresh-context review loop with the
  readiness reviewer. The plan is returned for the user to save.
- `hand_off_plan`: only when the user asks. Asks the user to approve the plan, then commits it to the feature's branch
  on the control repository as the user (plan_publish).
- `finalize_feature`: only when the user says the plan is final. Opens the feature's pull request,
  `[agentic-sdlc] <feature summary>`, from its branch into main (feature_finalize), and waits until a person has
  merged it: the approval of the feature, its design and its plans. The implementation is then ci_workflow_agent's.
"""

from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.workflow import Workflow
from pydantic import BaseModel, Field

from user_agent import team as team_context
from user_agent.identity import TEAM_KEY
from user_agent.mcp_client import StepError
from user_agent.workflows import (
    DRAFT_RULES,
    Kit,
    _end,
    _node,
    _stop,
    _strip,
    approval_gate,
    merge_gate,
    reading_budget,
    review_workflow,
    step_tools,
    with_scope,
)

PLAN_REVIEWERS = ("review-readiness",)  # DEC-0016: one fresh-context reviewer for a plan


class PlanIn(BaseModel):
    team: str
    control_id: str = Field(description="The feature's control ID; its design must be approved.")
    repo: str = Field("", description="The target repository (owner/name); the feature's first target if empty.")
    notes: str = ""


class HandOffPlanIn(BaseModel):
    team: str
    control_id: str
    repo: str = Field(description="The target repository the plan is for (owner/name).")
    content: str = Field(description="The plan as reviewed (Markdown).")


class FinalizeIn(BaseModel):
    team: str
    control_id: str
    description: str = Field("", description="What the feature delivers, its review findings and the user's decisions.")


def _pick_repo(status: dict[str, Any], wanted: str) -> str | None:
    targets = list(status.get("plans") or {}) or list(status.get("target_repositories") or [])
    if not wanted:
        return targets[0] if targets else None
    return next((r for r in targets if wanted.lower() in (r.lower(), r.rsplit("/", 1)[-1].lower())), None)


# The plan -------------------------------------------------------------------------------------------------------

PLAN_RULES = """

In this workflow the approved design, the feature and its stories (with their Jira keys) are in the message: you do
not need control_read_file. Read the target repository's code with repo_list and repo_read_file at its default
branch."""


def implementation_plan(kit: Kit) -> Workflow:
    p = "plan"
    key, reads = f"sdlc_wf:{p}:source", f"sdlc_wf:{p}:reads"

    async def source(ctx: Context, node_input: Any):
        control_id = node_input["control_id"]
        try:
            status = await kit.caller.call(ctx, "control_status", {"control_id": control_id, "include_content": True})
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        design = status["artifacts"]["design"]
        if not design.get("approved"):
            reason = design.get("reason") or "the design is not approved"
            return _stop(ctx, f"{control_id}'s design is not approved: {reason}. Hand it off first.", "not_approved")
        repo = _pick_repo(status, node_input.get("repo") or "")
        if repo is None:
            return _stop(
                ctx, f"{node_input.get('repo') or 'no repository'} is not one of the feature's targets", "not_found"
            )
        if ((status.get("plans") or {}).get(repo) or {}).get("merged"):
            return _stop(ctx, f"the plan for {repo} is merged already: request its implementation", "already_done")
        ctx.state[key] = {"control_id": control_id, "repo": repo, "design": design.get("content", "")}
        ctx.state[reads] = {}
        ctx.route = "go"
        keys = ", ".join(status.get("jira_keys") or []) or "-"
        return (
            f"Team: {node_input['team']}\nTarget repository: {repo}\n"
            f"Control ID: {control_id}\nJira keys: {keys}\n"
            f"{('Notes: ' + node_input['notes']) if node_input.get('notes') else ''}\n\n"
            f"# Feature and stories\n\n{status['artifacts']['feature'].get('content', '')}\n\n"
            f"# Design\n\n{design.get('content', '')}"
        )

    drafter = LlmAgent(
        name=f"{p}_drafter",
        model=kit.model(),
        mode="single_turn",
        instruction=team_context.instruction(
            lambda: kit.skill("implementation-plan"), skill="implementation-plan", rules=PLAN_RULES + DRAFT_RULES
        ),
        tools=step_tools(kit),
        before_tool_callback=reading_budget(reads),
    )

    async def to_review(ctx: Context, node_input: Any):
        return {"document": _strip(node_input), "context": ctx.state[key]["design"]}

    async def finish(ctx: Context, node_input: Any):
        found = ctx.state[key]
        return {
            "status": "drafted",
            "team": ctx.state.get(TEAM_KEY),
            "control_id": found["control_id"],
            "repo": found["repo"],
            **node_input,
            "next": "Save the plan with artifact_save and show it. It stays the user's own; when the user wants it on "
            "the feature's branch, call hand_off_plan.",
        }

    source_n, end = _node(source, f"{p}_source"), _end(f"{p}_end")
    return Workflow(
        name="implementation_plan",
        description="Draft the implementation plan for one target repository from a feature's approved design and "
        "its stories, review it with a fresh-context reviewer, and return it for the user to save. Writes nothing "
        "outside the user's own artifacts.",
        input_schema=PlanIn,
        edges=[
            *with_scope(kit, p, PlanIn, source_n, end),
            (source_n, {"go": drafter, "stop": end}),
            (
                drafter,
                _node(to_review, f"{p}_to_review"),
                review_workflow(kit, p, "implementation-plan", PLAN_REVIEWERS),
                _node(finish, f"{p}_finish"),
            ),
        ],
    )


def hand_off_plan(kit: Kit) -> Workflow:
    p = "hand_off_plan"
    ask, decide = approval_gate(p, "plan")

    async def publish(ctx: Context, node_input: Any):
        data = ctx.state[f"sdlc_wf:{p}:input"]
        args = {"control_id": data["control_id"], "repo": data["repo"], "content": data["content"]}
        try:
            out = await kit.caller.call(ctx, "plan_publish", args)
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        ctx.route = "done"
        return {
            "status": "committed",
            "control_id": out["control_id"],
            "repo": out.get("repo") or data["repo"],
            "branch": out.get("branch"),
            "next": "When every target repository has its plan and the user says the plan is final, call "
            "finalize_feature.",
        }

    publish_n, end = _node(publish, f"{p}_publish"), _end(f"{p}_end")
    return Workflow(
        name="hand_off_plan",
        description="Only when the user wants a reviewed implementation plan on the feature's branch: asks the user "
        "to approve it, then commits it to the feature's branch on the team's control repository as the user.",
        input_schema=HandOffPlanIn,
        edges=[
            *with_scope(kit, p, HandOffPlanIn, ask, end),
            (ask, decide),
            (decide, {"approved": publish_n, "stop": end}),
            (publish_n, {"done": end, "stop": end}),
        ],
    )


def finalize_feature(kit: Kit) -> Workflow:
    p = "finalize_feature"
    key = f"sdlc_wf:{p}:published"

    async def publish(ctx: Context, node_input: Any):
        args = {"control_id": node_input["control_id"], "description": node_input.get("description") or ""}
        try:
            out = await kit.caller.call(ctx, "feature_finalize", args)
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        ctx.state[key] = {
            "control_id": out["control_id"],
            "pull_request": out["pull_request"],
            "already_open": bool(out.get("already_open")),
        }
        ctx.route = "go"
        return out

    def merged(ctx: Context, status: dict[str, Any]) -> dict[str, Any]:
        found = status.get("feature_pull_request") or {}
        if found.get("state") == "merged":
            return {"approved": True, "merged_by": found.get("merged_by"), "url": found.get("url")}
        return {"approved": False, "reason": "the feature's pull request is not merged into main by a person yet"}

    wait, check = merge_gate(kit, p, "feature", merged)

    async def done(ctx: Context, node_input: Any):
        from user_agent.runs import implement

        published = ctx.state[key]
        out = {
            "status": "approved",
            "control_id": published["control_id"],
            "approved_by": node_input.get("merged_by"),
            "next": "The feature is approved: request its implementation (request_implementation).",
        }
        if kit.runs is not None:  # the implementation follows the merge (DEC-0018)
            requested = await implement(kit, ctx, published["control_id"], "")
            out["implementation"] = requested
            if requested.get("status") == "requested":
                out["next"] = "ci_workflow_agent is implementing the feature; ask how it is going (run_status)."
        ctx.route = "done"
        return out

    publish_n, end = _node(publish, f"{p}_publish"), _end(f"{p}_end")
    done_n = _node(done, f"{p}_approved")
    return Workflow(
        name="finalize_feature",
        description="Only when the user says the plan is final: opens the feature's pull request, [agentic-sdlc] "
        "<feature summary>, from its branch into main on the team's control repository, as the user, once the "
        "feature, the design and every target repository's plan are approved there; then waits until a person has "
        "merged it (the approval).",
        input_schema=FinalizeIn,
        edges=[
            *with_scope(kit, p, FinalizeIn, publish_n, end),
            (publish_n, {"go": wait, "stop": end}),
            (wait, check),
            (check, {"approved": done_n, "wait": wait, "stop": end}),
            (done_n, {"done": end}),
        ],
    )


def implementation_workflows(kit: Kit) -> list[Workflow]:
    return [implementation_plan(kit), hand_off_plan(kit), finalize_feature(kit)]
