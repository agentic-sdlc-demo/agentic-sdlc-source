"""Skills on demand and a team's context in the agent (DEC-0020, DEC-0022, DEC-0023; FR-SKILL-001 to FR-SKILL-003,
FR-KNOW-002). The model is a fake; the knowledge tools are local stand-ins with user_agent_mcp's names, and
user_agent_mcp's team_context and skill_get are faked."""

import asyncio
import time
from collections.abc import AsyncGenerator

from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.adk.tools.base_toolset import BaseToolset
from google.genai import types
from user_agent import team as team_context
from user_agent.identity import TEAM_KEY
from user_agent.knowledge import CHAT_SKILLS, KNOWLEDGE_TOOLS, global_skill, not_knowledge


def knowledge_search(query: str) -> dict:
    """Search the knowledge."""
    return {"results": [{"path": "a.md", "text": query}]}


def knowledge_graph(name: str) -> dict:
    """Explore the graph."""
    return {"nodes": []}


def knowledge_read(path: str) -> dict:
    """Read a file."""
    return {"text": "-"}


def knowledge_sources() -> dict:
    """List the sources."""
    return {"sources": []}


class Knowledge(BaseToolset):
    """Stands in for user_agent_mcp's toolset filtered to the knowledge tools."""

    async def get_tools(self, readonly_context=None):
        return [FunctionTool(f) for f in (knowledge_search, knowledge_graph, knowledge_read, knowledge_sources)]

    async def close(self) -> None:
        return None


PCI = "---\nname: payments-pci-review\ndescription: Card-data checklist.\n---\n# PCI\n\nCheck the PAN.\n"
CONTEXTS = {
    "payments": {
        "team": "payments",
        "config_version": "v1",
        "instructions": "Money is in minor units.",
        "extensions": {"design-specification": "Answer PCI scope."},
        "templates": {"design": "# <key>\n| Knowledge tags | x |"},
        "skills": [{"name": "payments-pci-review", "description": "Card-data checklist.", "tools": []}],
    },
    "platform": {"team": "platform", "config_version": "v1", "instructions": "", "skills": []},
}


class FakeMcp:
    def __init__(self):
        self.calls: list[tuple[str, dict, str | None]] = []

    async def call(self, ctx, tool, args=None):
        team = ctx.state.get(TEAM_KEY)
        self.calls.append((tool, args or {}, team))
        if tool == "team_context":
            return dict(CONTEXTS.get(team) or {"team": team, "skills": []})
        if tool == "skill_get" and team == "payments" and (args or {}).get("name") == "payments-pci-review":
            return {"name": "payments-pci-review", "files": {"SKILL.md": PCI}}
        raise AssertionError(f"unexpected {tool} {args} for {team}")


class Scripted(BaseLlm):
    """Plays its steps, one per request; records the tools and the instruction of each request."""

    model: str = "scripted"
    offered: list[set[str]] = []
    instructions: list[str] = []
    steps: list[types.Part] = []

    async def generate_content_async(self, llm_request, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.offered.append(set(llm_request.tools_dict))
        self.instructions.append(str(llm_request.config.system_instruction or ""))
        part = self.steps.pop(0) if self.steps else types.Part(text="done")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def call(name: str, **args) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def run(agent: Agent, text: str, state: dict | None = None, mcp: FakeMcp | None = None) -> dict:
    async def go():
        sessions = InMemorySessionService()
        await sessions.create_session(app_name="t", user_id="u", session_id="s", state=state or {})
        runner = Runner(app_name="t", agent=agent, session_service=sessions)
        message = types.Content(role="user", parts=[types.Part(text=text)])
        async for _ in runner.run_async(user_id="u", session_id="s", new_message=message):
            pass
        return (await sessions.get_session(app_name="t", user_id="u", session_id="s")).state

    return asyncio.run(go())


def chat_agent(llm, mcp):
    skills = team_context.TeamSkills([global_skill(n) for n in CHAT_SKILLS], [Knowledge()], mcp.call)

    async def refresh(callback_context):
        await team_context.refresh(callback_context, mcp.call)

    return Agent(
        name="user_agent",
        model=llm,
        instruction=team_context.instruction(lambda: "You are user_agent."),
        tools=[skills],
        before_agent_callback=refresh,
    )


def test_the_agent_starts_with_skill_names_only_and_tools_come_with_a_loaded_skill():
    mcp = FakeMcp()
    steps = [call("load_skill", skill_name="knowledge-lookup"), call("knowledge_search", query="x")]
    llm = Scripted(offered=[], instructions=[], steps=steps)
    run(chat_agent(llm, mcp), "what is a refund?")
    before, after = llm.offered[0], llm.offered[1]
    assert "load_skill" in before and not before & set(KNOWLEDGE_TOOLS) and "list_skills" not in before
    assert set(KNOWLEDGE_TOOLS) <= after
    first = llm.instructions[0]
    assert "knowledge-lookup" in first and "brainstorm" in first  # the catalog, names and descriptions
    assert "How to look things up" not in first  # not the skill's text until it is loaded


def test_in_a_teams_context_its_skills_and_instructions_join_and_load_on_demand():
    mcp = FakeMcp()
    llm = Scripted(offered=[], instructions=[], steps=[call("load_skill", skill_name="payments-pci-review")])
    state = run(chat_agent(llm, mcp), "check this", {TEAM_KEY: "payments"})
    first = llm.instructions[0]
    assert "payments-pci-review" in first and "Card-data checklist." in first and "Check the PAN" not in first
    assert "## Team payments\n\nMoney is in minor units." in first
    assert ("skill_get", {"name": "payments-pci-review"}, "payments") in mcp.calls
    assert state[team_context.CONTEXT_KEY]["team"] == "payments"
    assert "payments-pci-review" in state["_adk_activated_skill_user_agent"]


def test_another_teams_skills_are_never_listed():
    mcp = FakeMcp()
    llm = Scripted(offered=[], instructions=[], steps=[])
    run(chat_agent(llm, mcp), "hi", {TEAM_KEY: "platform"})
    assert "payments-pci-review" not in llm.instructions[0]
    run(chat_agent(Scripted(offered=[], instructions=[], steps=[]), mcp), "hi")  # broad: no team context at all
    assert ("team_context", {}, None) not in mcp.calls


def test_a_step_composes_skill_extension_template_and_instructions_with_the_rules_last():
    context = CONTEXTS["payments"]
    drafted = team_context.compose("SKILL", context, skill="design-specification", rules="\n\nRULES")
    order = [
        drafted.index(x) for x in ("SKILL", "Answer PCI scope.", "| Knowledge tags | x |", "Money is in minor", "RULES")
    ]
    assert order == sorted(order) and drafted.endswith("RULES")
    reviewed = team_context.compose("SKILL", context, skill="design-specification", reviewer=True, rules="\n\nR")
    assert "Answer PCI scope." in reviewed and "Money is in minor" not in reviewed and "Knowledge tags" not in reviewed
    assert team_context.compose("SKILL", {}, skill="design-specification", rules="\n\nR") == "SKILL\n\nR"


class State(dict):
    def to_dict(self):
        return dict(self)


class Ctx:
    def __init__(self, state):
        self.state = state


def test_the_copy_refreshes_on_a_team_change_or_age_and_goes_with_broad_scope():
    mcp = FakeMcp()
    ctx = Ctx(State({TEAM_KEY: "payments"}))
    asyncio.run(team_context.refresh(ctx, mcp.call))
    asyncio.run(team_context.refresh(ctx, mcp.call))  # fresh: not fetched again
    assert [c[0] for c in mcp.calls] == ["team_context"]
    ctx.state[team_context.CONTEXT_KEY]["fetched_at"] = time.time() - team_context.STALE_AFTER - 1
    asyncio.run(team_context.refresh(ctx, mcp.call))
    assert len(mcp.calls) == 2
    ctx.state["_adk_activated_skill_user_agent"] = ["knowledge-lookup", "payments-pci-review"]
    ctx.state[TEAM_KEY] = "platform"
    asyncio.run(team_context.refresh(ctx, mcp.call))
    assert ctx.state[team_context.CONTEXT_KEY]["team"] == "platform"
    assert ctx.state["_adk_activated_skill_user_agent"] == ["knowledge-lookup"]  # payments' skill put away
    ctx.state[TEAM_KEY] = None
    asyncio.run(team_context.refresh(ctx, mcp.call))
    assert ctx.state[team_context.CONTEXT_KEY] is None and team_context.context_of(ctx.state) == {}


def test_the_main_toolset_leaves_the_knowledge_tools_to_the_skill():
    class Named:
        def __init__(self, name):
            self.name = name

    assert not any(not_knowledge(Named(n)) for n in KNOWLEDGE_TOOLS)
    assert not_knowledge(Named("artifact_save")) and not_knowledge(Named("whoami"))


def test_no_surface_can_set_the_team_context():
    from user_agent.runtime import ALLOWED_STATE

    assert team_context.CONTEXT_KEY not in ALLOWED_STATE  # only the agent writes it (FR-SKILL-002)
