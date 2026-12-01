"""The knowledge tools come with the knowledge-lookup skill, loaded on demand in chat (DEC-0022, FR-KNOW-002).
The model is a fake; the knowledge tools are local stand-ins with user_agent_mcp's names."""

import asyncio
from collections.abc import AsyncGenerator

from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.adk.tools.base_toolset import BaseToolset
from google.genai import types
from user_agent.knowledge import KNOWLEDGE_TOOLS, knowledge_toolset, not_knowledge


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


class Scripted(BaseLlm):
    """Loads the skill, then searches, then answers; records the tools offered on each request."""

    model: str = "scripted"
    offered: list[set[str]] = []
    steps: list[types.Part] = []

    async def generate_content_async(self, llm_request, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        self.offered.append(set(llm_request.tools_dict))
        part = self.steps.pop(0) if self.steps else types.Part(text="done")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def call(name: str, **args) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def run(agent: Agent, text: str) -> None:
    async def go():
        runner = Runner(app_name="t", agent=agent, session_service=InMemorySessionService(), auto_create_session=True)
        message = types.Content(role="user", parts=[types.Part(text=text)])
        async for _ in runner.run_async(user_id="u", session_id="s", new_message=message):
            pass

    asyncio.run(go())


def test_the_knowledge_tools_appear_only_once_the_skill_is_loaded():
    llm = Scripted(
        offered=[], steps=[call("load_skill", skill_name="knowledge-lookup"), call("knowledge_search", query="x")]
    )
    agent = Agent(name="user_agent", model=llm, instruction="-", tools=[knowledge_toolset(Knowledge())])
    run(agent, "what is a refund?")
    before, after = llm.offered[0], llm.offered[1]
    assert "load_skill" in before and not before & set(KNOWLEDGE_TOOLS)
    assert set(KNOWLEDGE_TOOLS) <= after
    assert "list_skills" not in before  # listed in the instruction instead (EAGER)


def test_the_main_toolset_leaves_the_knowledge_tools_to_the_skill():
    class Named:
        def __init__(self, name):
            self.name = name

    assert not any(not_knowledge(Named(n)) for n in KNOWLEDGE_TOOLS)
    assert not_knowledge(Named("artifact_save")) and not_knowledge(Named("whoami"))
