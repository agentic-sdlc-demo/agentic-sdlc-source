"""Knowledge lookup as a skill with its tools (DEC-0022, FR-KNOW-002).

In chat, the knowledge tools come only with the `knowledge-lookup` skill: ADK's `SkillToolset` lists the skill in
the instruction and makes the tools available once the model loads it, on demand. Workflow steps are single-turn,
so they get the tools directly and the skill's text in their instruction. The tools are user_agent_mcp's, which
relays them to knowledge_mcp with the user's readable knowledge tags."""

import os
from typing import Any

from google.adk.skills import Skill, load_skill_from_dir
from google.adk.tools.skill_toolset import SkillDiscoveryMode, SkillToolset
from sdlc_adk import skills_dir

from user_agent.skills import PACKAGED, REPOSITORY

KNOWLEDGE_SKILL = "knowledge-lookup"
KNOWLEDGE_TOOLS = ["knowledge_search", "knowledge_graph", "knowledge_read", "knowledge_sources"]


def not_knowledge(tool: Any, readonly_context: Any = None) -> bool:
    """A tool filter: every user_agent_mcp tool except the ones the knowledge skill brings."""
    return tool.name not in KNOWLEDGE_TOOLS


def knowledge_skill() -> Skill:
    folder = skills_dir((os.environ.get("SDLC_SKILLS_DIR"), PACKAGED, REPOSITORY))
    return load_skill_from_dir(folder / KNOWLEDGE_SKILL)


def knowledge_toolset(knowledge_tools: Any) -> SkillToolset:
    """The skill, listed in the instruction; `knowledge_tools` (user_agent_mcp's, filtered to the knowledge tools)
    become available once it is loaded."""
    return SkillToolset(
        skills=[knowledge_skill()],
        additional_tools=[knowledge_tools],
        discovery_mode=SkillDiscoveryMode.EAGER,
    )
