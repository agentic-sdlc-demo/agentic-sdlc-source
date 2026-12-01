"""The global skills offered on demand, and the knowledge tools that come with knowledge-lookup (DEC-0022,
DEC-0023; FR-KNOW-002, FR-SKILL-003).

The agent starts with the skills' names and descriptions only (team.TeamSkills); a skill's text, and the tools it
lists, come when the model loads it. The knowledge tools are user_agent_mcp's, which relays them to knowledge_mcp
with the user's readable knowledge tags, so the agent's main toolset leaves them out."""

import os
from typing import Any

from google.adk.skills import Skill, load_skill_from_dir
from sdlc_adk import skills_dir

from user_agent.skills import PACKAGED, REPOSITORY

KNOWLEDGE_SKILL = "knowledge-lookup"
KNOWLEDGE_TOOLS = ["knowledge_search", "knowledge_graph", "knowledge_read", "knowledge_sources"]
CHAT_SKILLS = (KNOWLEDGE_SKILL, "brainstorm")  # the global skills in the chat's catalog (DEC-0023)
STEP_SKILLS = (KNOWLEDGE_SKILL,)  # and in a workflow step's, besides the step's own stage skill


def not_knowledge(tool: Any, readonly_context: Any = None) -> bool:
    """A tool filter: every user_agent_mcp tool except the ones the knowledge skill brings."""
    return tool.name not in KNOWLEDGE_TOOLS


def global_skill(name: str) -> Skill:
    folder = skills_dir((os.environ.get("SDLC_SKILLS_DIR"), PACKAGED, REPOSITORY))
    return load_skill_from_dir(folder / name)
