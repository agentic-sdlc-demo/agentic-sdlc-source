"""The SDLC workflows of user_agent, as ADK graph workflows the chat agent calls as tools (FR-SDLC-002 to
FR-SDLC-005, DEC-0012).

- `features_and_stories` and `design_specification` draft with a stage skill and run the fresh-context review loop
  (FR-SDLC-004). Their drafts stay the user's own: nothing is checked on, or written to, another system.
- `publish_feature` and `hand_off_design` run only when the user asks for a write: they open the pull request on
  the team's control repository, wait until a person has merged it, check the approval through user_agent_mcp, and
  then write (Jira issues) or hand on (the merge starts ci_workflow_agent).
- Every workflow starts by setting the run's team scope (FR-KNOW-004); changing a chat's team needs the user's
  confirmation.

Each pause for the user is an ADK `RequestInput`; the chat answers it and the workflow continues. Deterministic
steps call user_agent_mcp directly (`McpCaller`), so approvals are checked by the server, never by a prompt.
Reviewers are single-turn agents that receive only the document (and the stories it must satisfy), never the
conversation."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.events import RequestInput
from google.adk.workflow import START, FunctionNode, JoinNode, Workflow
from pydantic import BaseModel, Field

from user_agent import team as team_context
from user_agent.identity import TEAM_KEY
from user_agent.mcp_client import StepError
from user_agent.questions import (
    SEVERITY_ORDER,
    approval_question,
    merge_question,
    review_question,
    reviewer_name,
    scope_change_question,
    team_scope_question,
    title_of,
)

READ_TOOLS = [
    "knowledge_search",
    "knowledge_graph",
    "knowledge_read",
    "knowledge_sources",
    "team_systems",
    "jira_get_issue",
    "jira_search",
    "repo_list",
    "repo_read_file",
]
KNOWLEDGE_TAGS_ROW = re.compile(r"^\|\s*Knowledge tags\s*\|([^|\n]*)\|", re.M | re.I)


def knowledge_tags_of(design: str) -> list[str]:
    """The tags in a design's `Knowledge tags` header row (DEC-0022); user_agent_mcp keeps only the team's."""
    found = KNOWLEDGE_TAGS_ROW.search(design or "")
    words = re.split(r"[,\s]+", found.group(1)) if found else []
    return sorted({w.strip("`") for w in words if w.strip("`") and w.strip("`").lower() != "none"})


KNOWLEDGE_TOOLS = ("knowledge_search", "knowledge_graph", "knowledge_read", "knowledge_sources")
# A step's own tools: the knowledge tools come with the knowledge-lookup skill, loaded on demand (DEC-0023).
STEP_TOOLS = [t for t in READ_TOOLS if t not in KNOWLEDGE_TOOLS]


def step_tools(kit: "Kit") -> list:
    """A drafting, reviewing or revising step's tools: its read tools and the skill catalog of the run's team
    context (knowledge-lookup and the team's own skills), each loaded on demand (DEC-0023)."""
    return [kit.toolset(STEP_TOOLS), *([kit.skills()] if kit.skills else [])]


REVIEWERS = (
    "review-structure",
    "review-style",
    "review-clarity",
    "review-design",
    "review-readiness",
    "review-technical-detail",
    "review-simplicity",
)
SERIOUS = ("blocker", "major")
CLEAN_ROUNDS = 1  # stop after one clean round (the user's choice, 2026-11-25)
REVIEWERS_AT_ONCE = 3  # parallel reviewer calls, to soften bursts against the model's capacity
ASK_AT_ROUND = 5  # from the fifth round, ask whether to go on
FENCE = re.compile(r"^```[a-zA-Z]*\n(.*)\n```\s*$", re.S)
# A drafter's reading budget per draft (the user's choice, 2026-11-25): exploring the code took minutes.
READ_LIMITS = {"repo_read_file": 10, "repo_list": 5}


@dataclass
class Kit:
    """What the workflows need: a model per agent, user_agent_mcp for the deterministic steps, a read-only toolset
    for drafting and reviewing agents, and the skills."""

    model: Callable[[], Any]
    caller: Any
    toolset: Callable[[list[str]], Any]
    skill: Callable[[str], str]
    review_model: Callable[[], Any] | None = None  # the reviewers' model; the drafting model if not given
    skills: Callable[[], Any] | None = None  # a step's skill catalog (team.TeamSkills), loaded on demand (DEC-0023)
    runs: Any = None  # the event gateway's A2A client (sdlc_adk.A2AClient), for runs of ci_workflow_agent (DEC-0018)

    def reviewer_model(self) -> Any:
        return (self.review_model or self.model)()


# Inputs -------------------------------------------------------------------------------------------------------


class FeaturesIn(BaseModel):
    team: str = Field(description="One of the user's teams; the run works in its scope.")
    brief: str = Field(description="The brief or idea: problem, users, scope, constraints, success, open questions.")


class DesignIn(BaseModel):
    team: str
    feature: str = Field("", description="The user's own feature artifact (Markdown), when it is not published.")
    jira_key: str = Field("", description="Or a Jira feature created from the team's control repository.")
    control_id: str = Field("", description="Or the control ID of a published feature.")
    repositories: list[str] = Field(default_factory=list, description="Target repositories; the team default if empty.")
    notes: str = ""


class Item(BaseModel):
    summary: str
    description: str = ""


class FeatureItem(Item):
    estimate: str = Field("", description="High-level size: XS, S, M, L or XL.")
    estimate_note: str = Field("", description="What the size means here, such as: about 2-3 weeks for one team.")


class StoryItem(Item):
    story_points: int | None = Field(None, description="1, 2, 3, 5, 8 or 13 (13: split the story).")


class EpicChoice(BaseModel):
    key: str = Field("", description="An open epic the feature belongs to, as the draft names it.")
    summary: str = Field("", description="Or a proposed new epic: its summary.")
    description: str = ""


class PublishFeatureIn(BaseModel):
    team: str
    content: str = Field(description="The feature and stories as reviewed (Markdown).")
    summary: str = Field(description="A few words naming the feature.")
    feature: FeatureItem
    stories: list[StoryItem]
    epic: EpicChoice = Field(default_factory=EpicChoice, description="The epic from the draft: a key or a proposal.")
    project: str = Field("", description="A Jira project of the team; its default if empty.")
    repositories: list[str] = Field(default_factory=list, description="Target repositories; the team default if empty.")
    control_id: str = Field(
        "",
        description="The control ID of a feature already approved and opened (for example after Jira refused the "
        "issues): nothing is opened again; the Jira issues and branches are completed.",
    )


class HandOffIn(BaseModel):
    team: str
    content: str = Field(description="The design specification as reviewed (Markdown).")
    control_id: str = Field("", description="The approved feature it is for.")
    jira_keys: list[str] = Field(default_factory=list)


class ReviewIn(BaseModel):
    document: str
    context: str = ""


# Helpers ------------------------------------------------------------------------------------------------------


def _answer(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("result", value.get("answer", value))
    return value if isinstance(value, str) else json.dumps(value)


def _yes(value: Any) -> bool:
    return _answer(value).strip().lower() in ("yes", "y", "ok", "switch", "confirm", "true")


def _strip(text: Any) -> str:
    text = str(text or "").strip()
    match = FENCE.match(text)
    return match.group(1).strip() if match else text


def _stop(ctx: Context, reason: str, code: str = "stopped") -> dict[str, Any]:
    ctx.route = "stop"
    return {"status": "stopped", "code": code, "reason": reason}


def _node(func: Callable, name: str) -> FunctionNode:
    return FunctionNode(func=func, name=name)


def _end(name: str) -> FunctionNode:
    async def end(ctx: Context, node_input: Any):
        return node_input

    return _node(end, name)


# The team scope -----------------------------------------------------------------------------------------------


def scope_nodes(kit: Kit, prefix: str, model: type[BaseModel]):
    """scope -> (confirm -> apply) -> go. Sets the run's team, after confirming a change of the chat's team, and
    checks with user_agent_mcp that the user is in it."""
    key = f"sdlc_wf:{prefix}:input"

    async def enter(ctx: Context, team: str) -> dict[str, Any]:
        previous = ctx.state.get(TEAM_KEY)
        ctx.state[TEAM_KEY] = team
        try:
            systems = await kit.caller.call(ctx, "team_systems")
        except StepError as exc:
            ctx.state[TEAM_KEY] = previous
            return _stop(ctx, f"cannot work for team {team}: {exc.message or exc.code}", exc.code)
        try:
            await team_context.refresh(ctx, kit.caller.call, force=True)  # the run's team context (DEC-0020)
        except StepError as exc:
            ctx.state[TEAM_KEY] = previous
            return _stop(ctx, f"cannot read team {team}'s context: {exc.message or exc.code}", exc.code)
        ctx.route = "go"
        return {"team": team, "systems": (systems.get("teams") or {}).get(team) or {}, **ctx.state[key]}

    async def scope(ctx: Context, node_input: model):  # type: ignore[valid-type]
        data = node_input.model_dump()
        ctx.state[key] = data
        current = ctx.state.get(TEAM_KEY)
        if current and data["team"] != current:
            ctx.route = "confirm"
            return {"from": current, "to": data["team"]}
        return await enter(ctx, data["team"])

    async def confirm(ctx: Context, node_input: Any):
        asked = team_scope_question(node_input["from"], node_input["to"])
        yield RequestInput(
            message=asked["message"], payload={"kind": "team_scope", "summary": asked["summary"], **node_input}
        )

    async def apply(ctx: Context, node_input: Any):
        if not _yes(node_input):
            return _stop(ctx, "the user kept the chat's current team")
        return await enter(ctx, ctx.state[key]["team"])

    return (
        _node(scope, f"{prefix}_scope"),
        _node(confirm, f"{prefix}_confirm_team"),
        _node(apply, f"{prefix}_switch_team"),
    )


def with_scope(kit: Kit, prefix: str, model: type[BaseModel], first: Any, end: Any) -> list:
    scope, confirm, apply = scope_nodes(kit, prefix, model)
    return [
        (START, scope),
        (scope, {"go": first, "confirm": confirm, "stop": end}),
        (confirm, apply),
        (apply, {"go": first, "stop": end}),
    ]


# The review loop ----------------------------------------------------------------------------------------------

REVIEWER_RULES = """

You review the document in the message, and nothing else: you do not see, and must not ask about, the conversation
that produced it. Return only the JSON your instructions describe."""


def _findings(name: str, text: Any) -> list[dict[str, Any]]:
    try:
        data = json.loads(_strip(text))
        found = data.get("findings") if isinstance(data, dict) else None
    except (ValueError, TypeError):
        found = None
    if not isinstance(found, list):
        return [
            {"reviewer": name, "severity": "nit", "location": "-", "problem": "unreadable review", "suggestion": "-"}
        ]
    out = []
    for f in found:
        if isinstance(f, dict):
            severity = f.get("severity") if f.get("severity") in ("blocker", "major", "nit") else "nit"
            out.append(
                {
                    "reviewer": name,
                    "severity": severity,
                    **{k: str(f.get(k, "")) for k in ("location", "problem", "suggestion")},
                }
            )
    return out


def review_workflow(kit: Kit, kind: str, drafting_skill: str, reviewers_of: tuple[str, ...] = REVIEWERS) -> Workflow:
    """Reviewers in parallel, findings merged; a clean round ends the review; otherwise the user chooses
    which findings to apply, a reviser applies them, and the next round starts. From round five the user is asked
    whether to go on."""
    p = f"{kind}_review"
    k = f"sdlc_wf:{p}"

    async def begin(ctx: Context, node_input: ReviewIn):
        ctx.state[f"{k}:doc"], ctx.state[f"{k}:context"] = _strip(node_input.document), node_input.context
        ctx.state[f"{k}:round"], ctx.state[f"{k}:clean"], ctx.state[f"{k}:findings"] = 0, 0, []
        return ctx.state[f"{k}:doc"]

    async def round_(ctx: Context, node_input: Any):
        ctx.state[f"{k}:round"] = ctx.state.get(f"{k}:round", 0) + 1
        context = ctx.state.get(f"{k}:context") or ""
        text = f"# Document to review\n\n{ctx.state[f'{k}:doc']}"
        return text + (f"\n\n# What it must satisfy\n\n{context}" if context else "")

    reviewers = tuple(
        LlmAgent(
            name=name.replace("-", "_"),
            model=kit.reviewer_model(),
            mode="single_turn",
            instruction=team_context.instruction(
                lambda n=name: kit.skill(n), skill=name, reviewer=True, rules=REVIEWER_RULES
            ),
            tools=step_tools(kit),
        )
        for name in reviewers_of
    )
    join = JoinNode(name=f"{p}_join")

    async def merge(ctx: Context, node_input: Any):
        findings = []
        for name, text in sorted((node_input or {}).items()):
            findings += _findings(name.replace("_", "-"), text)
        findings.sort(key=lambda f: SEVERITY_ORDER.get(f["severity"], len(SEVERITY_ORDER)))  # most serious first
        for i, f in enumerate(findings, 1):
            f["id"], f["reviewer_name"] = f"F{i}", reviewer_name(f["reviewer"])
        serious = [f for f in findings if f["severity"] in SERIOUS]
        ctx.state[f"{k}:findings"] = findings
        ctx.state[f"{k}:clean"] = 0 if serious else ctx.state.get(f"{k}:clean", 0) + 1
        if not serious:
            ctx.route = "done" if ctx.state[f"{k}:clean"] >= CLEAN_ROUNDS else "again"
        else:
            ctx.route = "ask"
        return {"round": ctx.state[f"{k}:round"], "findings": findings}

    async def ask(ctx: Context, node_input: Any):
        n = ctx.state[f"{k}:round"]
        asked = review_question(kind, title_of(ctx.state[f"{k}:doc"]), n, node_input["findings"], ASK_AT_ROUND)
        yield RequestInput(
            message=asked["message"],
            payload={
                "kind": "review_findings",
                "summary": asked["summary"],
                "document": asked["document"],
                "counts": asked["counts"],
                **node_input,
            },
        )

    async def decide(ctx: Context, node_input: Any):
        answer = _answer(node_input).strip()
        if answer.lower() in ("stop", "keep", "none", "done", "no", ""):
            ctx.route = "done"
            return None
        findings = ctx.state[f"{k}:findings"]
        ids = set(re.findall(r"\bF\d+\b", answer))
        chosen = findings if answer.lower().startswith("all") else [f for f in findings if f["id"] in ids]
        ctx.route = "revise"
        listed = "\n".join(
            f"- {f['id']} ({f['severity']}, {f['location']}): {f['problem']} -> {f['suggestion']}" for f in chosen
        )
        return (
            "Revise the document below. Apply these review findings:\n"
            f"{listed or '- (none chosen)'}\n\nThe user's instructions: {answer}\n\n"
            "Return only the complete revised Markdown document.\n\n"
            f"# Document\n\n{ctx.state[f'{k}:doc']}"
        )

    reviser = LlmAgent(
        name=f"{p}_reviser",
        model=kit.model(),
        mode="single_turn",
        instruction=team_context.instruction(
            lambda: kit.skill(drafting_skill),
            skill=drafting_skill,
            rules="\n\nYou now revise an existing draft as the message asks. Keep everything else as it is. Return "
            "only the complete Markdown document; do not save it.",
        ),
        tools=step_tools(kit),
    )

    async def accept(ctx: Context, node_input: Any):
        ctx.state[f"{k}:doc"], ctx.state[f"{k}:clean"] = _strip(node_input), 0
        return ctx.state[f"{k}:doc"]

    async def done(ctx: Context, node_input: Any):
        findings = ctx.state.get(f"{k}:findings") or []
        return {
            "document": ctx.state[f"{k}:doc"],
            "rounds": ctx.state.get(f"{k}:round", 0),
            "open_findings": findings if ctx.state.get(f"{k}:clean", 0) < CLEAN_ROUNDS else [],
        }

    begin_n, round_n, merge_n = _node(begin, f"{p}_begin"), _node(round_, f"{p}_round"), _node(merge, f"{p}_merge")
    ask_n, decide_n, accept_n, done_n = (
        _node(ask, f"{p}_ask"),
        _node(decide, f"{p}_decide"),
        _node(accept, f"{p}_accept"),
        _node(done, f"{p}_done"),
    )
    return Workflow(
        name=p,
        input_schema=ReviewIn,
        max_concurrency=REVIEWERS_AT_ONCE,
        edges=[
            (START, begin_n, round_n),
            (round_n, reviewers),
            (reviewers, join),
            (join, merge_n),
            (merge_n, {"again": round_n, "ask": ask_n, "done": done_n}),
            (ask_n, decide_n),
            (decide_n, {"revise": reviser, "done": done_n}),
            (reviser, accept_n, round_n),
        ],
    )


# Drafting workflows -------------------------------------------------------------------------------------------

DRAFT_RULES = f"""

You work inside a workflow step: you cannot ask the user anything. Draft from the message and from what you find with
your tools; put what you could not settle under Open questions. Return only the Markdown document; do not save it.
You may read at most {READ_LIMITS["repo_read_file"]} files and list at most {READ_LIMITS["repo_list"]} folders: pick
the most relevant ones (search the knowledge first; it points to the right files), then write."""


def reading_budget(state_key: str):
    """A before-tool callback that refuses reads beyond READ_LIMITS; the count lives in the run's state under
    `state_key`, which the step before the drafter resets."""

    def check(tool, args, tool_context):
        limit = READ_LIMITS.get(getattr(tool, "name", ""))
        if limit is None:
            return None
        used = dict(tool_context.state.get(state_key) or {})
        count = used.get(tool.name, 0)
        if count >= limit:
            return {
                "error": "read_limit",
                "message": f"the reading budget ({limit} {tool.name} calls) is used up: "
                "write the draft from what you have",
            }
        used[tool.name] = count + 1
        tool_context.state[state_key] = used
        return None

    return check


def features_and_stories(kit: Kit) -> Workflow:
    p = "features"

    reads = f"sdlc_wf:{p}:reads"

    async def prompt(ctx: Context, node_input: Any):
        ctx.state[reads] = {}
        return f"Team: {node_input['team']}\n\n# Brief\n\n{node_input['brief']}"

    drafter = LlmAgent(
        name=f"{p}_drafter",
        model=kit.model(),
        mode="single_turn",
        instruction=team_context.instruction(
            lambda: kit.skill("features-and-stories"), skill="features-and-stories", rules=DRAFT_RULES
        ),
        tools=step_tools(kit),
        before_tool_callback=reading_budget(reads),
    )

    async def to_review(ctx: Context, node_input: Any):
        return {"document": _strip(node_input), "context": ""}

    async def finish(ctx: Context, node_input: Any):
        return {
            "status": "drafted",
            "team": ctx.state.get(TEAM_KEY),
            **node_input,
            "next": "Save the draft with artifact_save and show it. It stays the user's own; when the user asks to "
            "add it to Jira, call publish_feature.",
        }

    prompt_n, end = _node(prompt, f"{p}_prompt"), _end(f"{p}_end")
    return Workflow(
        name="features_and_stories",
        description="Draft one feature with its user stories from a brief, review it with fresh-context reviewers, "
        "and return it for the user to save. Writes nothing outside the user's own artifacts.",
        input_schema=FeaturesIn,
        edges=[
            *with_scope(kit, p, FeaturesIn, prompt_n, end),
            (
                prompt_n,
                drafter,
                _node(to_review, f"{p}_to_review"),
                review_workflow(kit, p, "features-and-stories"),
                _node(finish, f"{p}_finish"),
            ),
        ],
    )


def design_specification(kit: Kit) -> Workflow:
    p = "design"
    key = f"sdlc_wf:{p}:source"
    reads = f"sdlc_wf:{p}:reads"

    async def source(ctx: Context, node_input: Any):
        """The feature to design from: the user's own (no check), or a published one (approved on the team's
        control repository and recorded in Jira)."""
        found: dict[str, Any] = {
            "control_id": node_input.get("control_id") or "",
            "jira_key": node_input.get("jira_key") or "",
        }
        try:
            if found["jira_key"]:
                status = await kit.caller.call(
                    ctx, "control_status", {"jira_key": found["jira_key"], "include_content": True}
                )
                if not status["artifacts"]["feature"]["approved"] or not status.get("jira_feature_recorded"):
                    return _stop(
                        ctx,
                        f"{found['jira_key']} is not an approved feature on the team's control repository",
                        "not_approved",
                    )
                issue = await kit.caller.call(ctx, "jira_get_issue", {"key": found["jira_key"]})
                stories = "\n".join(f"- {s['key']}: {s.get('summary', '')}" for s in issue.get("stories") or [])
                feature = (
                    status["artifacts"]["feature"].get("content", "") + f"\n\n# Jira\n\n{found['jira_key']}\n{stories}"
                )
                found["control_id"] = status["control_id"]
            elif found["control_id"]:
                status = await kit.caller.call(
                    ctx, "control_status", {"control_id": found["control_id"], "include_content": True}
                )
                if not status["artifacts"]["feature"]["approved"]:
                    return _stop(
                        ctx, f"{found['control_id']} is not approved on the team's control repository", "not_approved"
                    )
                feature = status["artifacts"]["feature"].get("content", "")
            elif (node_input.get("feature") or "").strip():
                feature = node_input["feature"]
            else:
                return _stop(
                    ctx, "name the feature: the user's own feature artifact, a Jira key or a control ID", "no_feature"
                )
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        repos = node_input.get("repositories") or [
            r["repo"] for r in (node_input.get("systems") or {}).get("repositories") or [] if r.get("default")
        ]
        found |= {"feature": feature, "repositories": repos}
        ctx.state[key], ctx.state[reads] = found, {}
        ctx.route = "go"
        return (
            f"Team: {node_input['team']}\nTarget repositories: {', '.join(repos) or '(none declared)'}\n"
            f"{('Notes: ' + node_input['notes']) if node_input.get('notes') else ''}\n\n"
            f"# Feature and stories\n\n{feature}"
        )

    drafter = LlmAgent(
        name=f"{p}_drafter",
        model=kit.model(),
        mode="single_turn",
        instruction=team_context.instruction(
            lambda: kit.skill("design-specification"), skill="design-specification", rules=DRAFT_RULES
        ),
        tools=step_tools(kit),
        before_tool_callback=reading_budget(reads),
    )

    async def to_review(ctx: Context, node_input: Any):
        return {"document": _strip(node_input), "context": ctx.state[key]["feature"]}

    async def finish(ctx: Context, node_input: Any):
        found = ctx.state[key]
        return {
            "status": "drafted",
            "team": ctx.state.get(TEAM_KEY),
            "control_id": found["control_id"],
            "jira_key": found["jira_key"],
            "repositories": found["repositories"],
            **node_input,
            "next": "Save the design with artifact_save and show it. It stays the user's own; when the user asks to "
            "hand it to implementation, call hand_off_design.",
        }

    source_n, end = _node(source, f"{p}_source"), _end(f"{p}_end")
    return Workflow(
        name="design_specification",
        description="Draft a design specification from the user's own feature artifact, or from a feature published "
        "on the team's control repository (by Jira key or control ID), review it with fresh-context reviewers, and "
        "return it for the user to save. Writes nothing outside the user's own artifacts.",
        input_schema=DesignIn,
        edges=[
            *with_scope(kit, p, DesignIn, source_n, end),
            (source_n, {"go": drafter, "stop": end}),
            (
                drafter,
                _node(to_review, f"{p}_to_review"),
                review_workflow(kit, p, "design-specification"),
                _node(finish, f"{p}_finish"),
            ),
        ],
    )


# Publishing workflows: control repository, merge, then the write --------------------------------------------


def merge_gate(kit: Kit, p: str, kind: str, found_of: Callable[[Context, dict], dict] | None = None):
    """wait -> check: asks the user to have the pull request merged, then checks the approval with user_agent_mcp;
    not approved yet goes back to waiting, 'cancel' stops. `found_of` picks the artifact's approval out of
    control_status (default: `artifacts[kind]`; a plan's is under `plans`)."""
    key = f"sdlc_wf:{p}:published"

    async def wait(ctx: Context, node_input: Any):
        published = ctx.state[key]
        reason = node_input.get("reason") if isinstance(node_input, dict) else None
        asked = merge_question(published, reason)
        yield RequestInput(
            message=asked["message"], payload={"kind": "merge_wait", "summary": asked["summary"], **published}
        )

    async def check(ctx: Context, node_input: Any):
        if _answer(node_input).strip().lower().startswith("cancel"):
            return _stop(ctx, "the user stopped before the merge; the pull request stays open", "cancelled")
        published = ctx.state[key]
        try:
            status = await kit.caller.call(ctx, "control_status", {"control_id": published["control_id"]})
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        found = found_of(ctx, status) if found_of else status["artifacts"][kind]
        if not found.get("approved"):
            ctx.route = "wait"
            return {"reason": found.get("reason") or "the pull request is not merged"}
        ctx.state[f"{key}:approval"] = found
        ctx.state[f"{key}:writes"] = status.get("writes") or []
        ctx.route = "approved"
        return found

    return _node(wait, f"{p}_wait_for_merge"), _node(check, f"{p}_check_approval")


def approval_gate(p: str, doc_kind: str):
    """ask -> decide: the user's approval in chat of an artifact before it is committed (DEC-0018). `ask` keeps the
    workflow's input under `sdlc_wf:<p>:input`; a yes routes `approved`, anything else stops with nothing written."""
    key = f"sdlc_wf:{p}:input"

    async def ask(ctx: Context, node_input: Any):
        data = node_input.model_dump() if isinstance(node_input, BaseModel) else dict(node_input)
        ctx.state[key] = data
        asked = approval_question(doc_kind, data)
        yield RequestInput(
            message=asked["message"],
            payload={
                "kind": "artifact_approval",
                "summary": asked["summary"],
                "document": asked["document"],
                "control_id": data.get("control_id"),
                "repo": data.get("repo"),
            },
        )

    async def decide(ctx: Context, node_input: Any):
        if not _yes(node_input):
            return _stop(ctx, "the user did not approve it; nothing was written", "not_approved")
        ctx.route = "approved"
        return ctx.state[key]

    return _node(ask, f"{p}_ask_approval"), _node(decide, f"{p}_decide")


def _choice(value: Any) -> dict[str, Any]:
    """The user's answer to the feature approval: {"approve": bool, "epic": key, "create_epic": bool}, from the card
    (an object) or from text ("yes", "no", "PAY-5", "create")."""
    if isinstance(value, dict) and "result" in value:
        value = value["result"]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            text = value.strip()
            key = re.search(r"\b[A-Z][A-Z0-9_]+-[0-9]+\b", text)
            no = text.lower().startswith(("no", "reject", "cancel", "stop"))
            return {"approve": not no, "epic": key.group(0) if key else "", "create_epic": "create" in text.lower()}
    if not isinstance(value, dict):
        return {"approve": False}
    return {
        "approve": bool(value.get("approve")),
        "epic": str(value.get("epic") or ""),
        "create_epic": bool(value.get("create_epic")),
    }


def publish_feature(kit: Kit) -> Workflow:
    """DEC-0013, DEC-0018: the user approves the feature and its stories in chat and chooses the epic (an open one,
    or the proposed one, created on their yes); then the feature's branch `agentic-sdlc/feature/<control-id>` opens
    on the control repository with the approval recorded, the Jira issues are created under the epic (Epic, Feature,
    User Stories as sub-tasks, reusing open ones), and the target repositories are recorded on the branch."""
    p = "publish_feature"
    key = f"sdlc_wf:{p}:state"

    async def epics(ctx: Context, node_input: Any):
        """The open epics of the project, for the approval card; a retry with a control ID skips the question."""
        jira = next((j for j in (node_input.get("systems") or {}).get("jira") or [] if j.get("default")), {})
        ctx.state[key] = {"input": node_input, "epic_type": jira.get("epic_type", "Epic")}
        if node_input.get("control_id"):
            ctx.state[key] |= {
                "control_id": node_input["control_id"],
                "choice": {
                    "approve": True,
                    "epic": node_input["epic"].get("key") or "",
                    "create_epic": not node_input["epic"].get("key") and bool(node_input["epic"].get("summary")),
                },
            }
            ctx.route = "approved"
            return {"control_id": node_input["control_id"]}
        try:
            args = {"issue_type": ctx.state[key]["epic_type"], "open_only": True}
            found = await kit.caller.call(ctx, "jira_search", args)
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        ctx.route = "ask"
        return [
            {"key": i["key"], "summary": i.get("summary", ""), "url": i.get("url", "")}
            for i in found.get("issues") or []
        ]

    async def ask(ctx: Context, node_input: Any):
        data = ctx.state[key]["input"]
        chosen = data["epic"].get("key") or ""
        proposed = {"summary": data["epic"].get("summary") or "", "description": data["epic"].get("description") or ""}
        stories = [{"summary": s["summary"], "story_points": s.get("story_points")} for s in data["stories"]]
        yield RequestInput(
            message=(
                f"Approve the feature “{data['feature']['summary']}” with {len(stories)} user stories for Jira? "
                "Choose its epic. On approval I open the feature branch and create the issues as you."
            ),
            payload={
                "kind": "feature_approval",
                "feature": {"summary": data["feature"]["summary"], "estimate": data["feature"].get("estimate") or ""},
                "stories": stories,
                "epics": node_input,
                "chosen_epic": chosen,
                "proposed_epic": proposed if proposed["summary"] else None,
            },
        )

    async def decide(ctx: Context, node_input: Any):
        choice = _choice(node_input)
        if not choice["approve"]:
            return _stop(ctx, "the user did not approve the feature; nothing was written", "not_approved")
        data = ctx.state[key]["input"]
        if not choice["epic"] and not (choice["create_epic"] and data["epic"].get("summary")):
            return _stop(ctx, "every feature needs an epic: choose an open one or confirm the proposed one", "no_epic")
        ctx.state[key] = {**ctx.state[key], "choice": choice}
        ctx.route = "approved"
        return choice

    async def open_feature(ctx: Context, node_input: Any):
        state = ctx.state[key]
        data = state["input"]
        try:
            args = {"content": data["content"], "summary": data["summary"]}
            if state.get("control_id"):
                args = {"control_id": state["control_id"]}
            elif state["choice"].get("epic"):
                args["epic"] = state["choice"]["epic"]
            out = await kit.caller.call(ctx, "feature_open", args)
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        ctx.state[key] = {**state, "control_id": out["control_id"], "branch": out["branch"]}
        ctx.route = "go"
        return out

    async def create(ctx: Context, node_input: Any):
        state = ctx.state[key]
        data, choice = state["input"], state["choice"]
        feature = {k: v for k, v in data["feature"].items() if v not in ("", None)}
        stories = [{k: v for k, v in s.items() if v not in ("", None)} for s in data["stories"]]
        epic = (
            {"key": choice["epic"]}
            if choice.get("epic")
            else {
                "summary": data["epic"]["summary"],
                "description": data["epic"].get("description") or "",
                "create": True,
            }
        )
        args = {"control_id": state["control_id"], "epic": epic, "feature": feature, "stories": stories}
        if data.get("project"):
            args["project"] = data["project"]
        try:
            made = await kit.caller.call(ctx, "jira_create_feature", args)
        except StepError as exc:
            if exc.code != "already_done":
                # approved and opened, but Jira refused: retry with this control ID, never open it again
                return {
                    **_stop(ctx, exc.message or exc.code, exc.code),
                    "control_id": state["control_id"],
                    "next": f"The feature is approved and opened as {state['control_id']}. Fix the cause with the "
                    f"user, then call publish_feature again with control_id {state['control_id']}.",
                }
            made = {"already_done": True}
        ctx.state[key] = {**state, "jira": made}
        ctx.route = "go"
        return made

    async def branches(ctx: Context, node_input: Any):
        state = ctx.state[key]
        args = {"control_id": state["control_id"]}
        if state["input"].get("repositories"):
            args["repositories"] = state["input"]["repositories"]
        try:
            out = await kit.caller.call(ctx, "feature_targets", args)
        except StepError as exc:
            return {
                **_stop(ctx, f"Jira is done; recording the targets failed: {exc.message or exc.code}", exc.code),
                "control_id": state["control_id"],
            }
        ctx.route = "done"
        made = state.get("jira") or {}
        return {
            "status": "done",
            "control_id": state["control_id"],
            "branch": state.get("branch"),
            "target_repositories": out.get("repositories") or [],
            **{k: made[k] for k in ("epic", "feature", "stories", "reused") if k in made},
        }

    epics_n, end = _node(epics, f"{p}_open_epics"), _end(f"{p}_end")
    ask_n, decide_n = _node(ask, f"{p}_ask_approval"), _node(decide, f"{p}_decide")
    open_n, create_n, branches_n = (
        _node(open_feature, f"{p}_open_feature_branch"),
        _node(create, f"{p}_create_in_jira"),
        _node(branches, f"{p}_record_targets"),
    )
    return Workflow(
        name="publish_feature",
        description="Only when the user wants the reviewed feature and its stories in Jira: shows the open epics and "
        "asks the user to approve the feature and choose (or confirm creating) its epic; then opens the feature's "
        "branch on the team's control repository with the approval recorded, creates the Epic, Feature and User "
        "Stories (sub-tasks) as the user, reusing open issues, and records the target repositories.",
        input_schema=PublishFeatureIn,
        edges=[
            *with_scope(kit, p, PublishFeatureIn, epics_n, end),
            (epics_n, {"ask": ask_n, "approved": open_n, "stop": end}),
            (ask_n, decide_n),
            (decide_n, {"approved": open_n, "stop": end}),
            (open_n, {"go": create_n, "stop": end}),
            (create_n, {"go": branches_n, "stop": end}),
            (branches_n, {"done": end, "stop": end}),
        ],
    )


def hand_off_design(kit: Kit) -> Workflow:
    """DEC-0018: the user approves the reviewed design in chat; it is committed to the feature's branch as the user
    and linked to the Jira feature. No pull request: the feature's one pull request into main comes with the plans."""
    p = "hand_off_design"

    ask, decide = approval_gate(p, "design")

    async def check(ctx: Context, node_input: Any):
        if not node_input.get("control_id"):
            return _stop(
                ctx,
                "a design is handed off on its feature's branch: approve and open the feature first (publish_feature)",
                "no_feature",
            )
        ctx.route = "go"
        return node_input

    async def publish(ctx: Context, node_input: Any):
        args = {
            "kind": "design",
            "content": node_input["content"],
            "control_id": node_input["control_id"],
            "jira_keys": node_input.get("jira_keys") or [],
            "knowledge_tags": knowledge_tags_of(node_input["content"]),
        }
        try:
            out = await kit.caller.call(ctx, "control_publish", args)
            status = await kit.caller.call(ctx, "control_status", {"control_id": node_input["control_id"]})
        except StepError as exc:
            return _stop(ctx, exc.message or exc.code, exc.code)
        linked = None
        if any(w.get("action") == "create_feature" for w in status.get("writes") or ()):
            try:
                linked = (await kit.caller.call(ctx, "jira_link_design", {"control_id": out["control_id"]}))["feature"]
            except StepError as exc:
                return _stop(ctx, f"committed, but the Jira link failed: {exc.message or exc.code}", exc.code)
        ctx.route = "done"
        return {
            "status": "committed",
            "control_id": out["control_id"],
            "branch": out.get("branch"),
            "jira_feature_linked": linked,
            "knowledge_tags": out.get("knowledge_tags") or [],
            **({"knowledge_tags_dropped": out["knowledge_tags_dropped"]} if out.get("knowledge_tags_dropped") else {}),
            "next": "Draft the implementation plan for each target repository (implementation_plan).",
        }

    check_n, publish_n, end = _node(check, f"{p}_check"), _node(publish, f"{p}_publish"), _end(f"{p}_end")
    return Workflow(
        name="hand_off_design",
        description="Only when the user wants a reviewed design specification on the feature's branch: asks the user "
        "to approve it, then commits it to the feature's branch on the team's control repository as the user and "
        "links it to the Jira feature when there is one.",
        input_schema=HandOffIn,
        edges=[
            *with_scope(kit, p, HandOffIn, check_n, end),
            (check_n, {"go": ask, "stop": end}),
            (ask, decide),
            (decide, {"approved": publish_n, "stop": end}),
            (publish_n, {"done": end, "stop": end}),
        ],
    )


class ScopeIn(BaseModel):
    team: str = Field(description="One of the user's teams, or none to return the chat to broad knowledge search.")


BROAD = ("none", "broad", "")


def set_team_scope(kit: Kit) -> Workflow:
    """The chat's team scope, set or cleared after the user confirms (FR-KNOW-004, FR-SKILL-002; DEC-0020)."""
    p = "set_team_scope"
    key = f"sdlc_wf:{p}:to"

    async def ask(ctx: Context, node_input: ScopeIn):
        wanted = node_input.team.strip()
        wanted = "" if wanted.lower() in BROAD else wanted
        current = ctx.state.get(TEAM_KEY) or ""
        if wanted == current:
            ctx.route = "same"
            return {"status": "unchanged", "team": current or None}
        ctx.state[key] = wanted
        asked = scope_change_question(current, wanted)
        ctx.route = "ask"
        return {"from": current or "broad search", "to": wanted or "broad search", **asked}

    async def confirm(ctx: Context, node_input: Any):
        yield RequestInput(
            message=node_input["message"],
            payload={
                "kind": "team_scope",
                "summary": node_input["summary"],
                "from": node_input["from"],
                "to": node_input["to"],
            },
        )

    async def apply(ctx: Context, node_input: Any):
        if not _yes(node_input):
            return _stop(ctx, "the user kept the chat's scope")
        wanted, previous = ctx.state[key], ctx.state.get(TEAM_KEY)
        ctx.state[TEAM_KEY] = wanted or None
        try:
            if wanted:
                await kit.caller.call(ctx, "team_systems")  # the user must be in the team
            await team_context.refresh(ctx, kit.caller.call, force=True)
        except StepError as exc:
            ctx.state[TEAM_KEY] = previous
            return _stop(ctx, f"cannot work for team {wanted}: {exc.message or exc.code}", exc.code)
        ctx.route = "done"
        return {"status": "set", "team": wanted or None, "scope": f"team {wanted}" if wanted else "broad search"}

    ask_n, confirm_n, apply_n, end = (
        _node(ask, f"{p}_ask"),
        _node(confirm, f"{p}_confirm"),
        _node(apply, f"{p}_apply"),
        _end(f"{p}_end"),
    )
    return Workflow(
        name="set_team_scope",
        description="Set the chat's team scope to one of the user's teams, or `none` to return to broad knowledge "
        "search over every source the user may read. Asks the user to confirm. Use it only when the user asks.",
        input_schema=ScopeIn,
        edges=[
            (START, ask_n),
            (ask_n, {"ask": confirm_n, "same": end}),
            (confirm_n, apply_n),
            (apply_n, {"done": end, "stop": end}),
        ],
    )


def build_workflows(kit: Kit) -> list[Workflow]:
    from user_agent.implementation import implementation_workflows
    from user_agent.records import record_workflows
    from user_agent.runs import run_workflows

    return [
        set_team_scope(kit),
        features_and_stories(kit),
        design_specification(kit),
        publish_feature(kit),
        hand_off_design(kit),
        *implementation_workflows(kit),
        *run_workflows(kit),
        *record_workflows(kit),
    ]
