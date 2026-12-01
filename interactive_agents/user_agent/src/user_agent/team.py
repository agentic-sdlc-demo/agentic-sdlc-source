"""A team's context in the agent (DEC-0020, DEC-0023; FR-SKILL-001, FR-SKILL-002, FR-SKILL-003).

- **The copy:** the context of the session's team (`sdlc_team`) is kept in session state under `sdlc_team_context`,
  written only here, never by a surface (it is not in the runtime's allowed state). It is fetched from
  user_agent_mcp's `team_context` when the team scope is set, and again at the start of a turn when it is older than
  5 minutes or belongs to another team; it is removed when the chat returns to broad scope.
- **Instructions:** each step's instruction is built at each model call. The parts come in this order:
  1. the global skill;
  2. the team's extension of it;
  3. the team's template for the document;
  4. the team's instructions addendum (not for fresh-context reviewers);
  5. the platform's fixed rules, last.
- **Skills on demand:** `TeamSkills` gives the model a catalog (names and descriptions) of the global skills offered
  there and, in a team's context, the team's own skills, through one ADK `SkillToolset` per team and configuration
  version; a skill's text and tools come when the model loads it. When the scope changes, the previous team's
  loaded skills are put away."""

import re
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import yaml
from google.adk.skills import Frontmatter, Resources, Skill
from google.adk.tools.base_toolset import BaseToolset
from google.adk.tools.skill_toolset import SkillDiscoveryMode, SkillToolset

from user_agent.identity import TEAM_KEY

CONTEXT_KEY = "sdlc_team_context"
STALE_AFTER = 300  # seconds: a newly activated bundle reaches open chats within 5 minutes (DEC-0020)
ACTIVATED_PREFIX = "_adk_activated_skill_"  # ADK's state key of an agent's loaded skills
FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)
TEMPLATE_OF = {"features-and-stories": "feature", "design-specification": "design", "implementation-plan": "plan"}

Fetch = Callable[[Any, str, dict[str, Any]], Awaitable[dict[str, Any]]]  # (ctx, tool, args) -> result


# The copy in state -----------------------------------------------------------------------------------------------


def context_of(state: Any) -> dict[str, Any]:
    """The kept context, when it belongs to the session's current team; otherwise none."""
    team = state.get(TEAM_KEY)
    kept = state.get(CONTEXT_KEY) or {}
    return kept if team and kept.get("team") == team else {}


async def refresh(ctx: Any, fetch: Fetch, *, force: bool = False) -> None:
    """Keeps `sdlc_team_context` in step with the session's team: fetched when missing, of another team, older than
    STALE_AFTER, or when `force`; removed without a team."""
    team = ctx.state.get(TEAM_KEY)
    kept = ctx.state.get(CONTEXT_KEY) or {}
    if not team:
        if kept:
            put_away(ctx.state, kept.get("team"))
            ctx.state[CONTEXT_KEY] = None
        return
    fresh = kept.get("team") == team and time.time() - float(kept.get("fetched_at") or 0) < STALE_AFTER
    if fresh and not force:
        return
    found = await fetch(ctx, "team_context", {})
    if kept.get("team") and kept.get("team") != team:
        put_away(ctx.state, kept["team"])
    ctx.state[CONTEXT_KEY] = {**found, "team": team, "fetched_at": time.time()}


def put_away(state: Any, team: str | None) -> None:
    """Unloads the skills of `team` from every agent of the session: their text and tools leave the context."""
    if not team:
        return
    prefix = f"{team}-"
    for key in [k for k in state.to_dict() if k.startswith(ACTIVATED_PREFIX)] if hasattr(state, "to_dict") else []:
        loaded = list(state.get(key) or [])
        kept = [name for name in loaded if not name.startswith(prefix)]
        if kept != loaded:
            state[key] = kept


# Instructions ----------------------------------------------------------------------------------------------------


def compose(
    base: str, context: dict[str, Any], *, skill: str | None = None, reviewer: bool = False, rules: str = ""
) -> str:
    """One step's instruction from its parts, the platform's fixed rules last (DEC-0020)."""
    parts = [base]
    team = context.get("team") or ""
    if skill and (extension := (context.get("extensions") or {}).get(skill)):
        parts.append(f"## Team {team} additions to this skill\n\n{extension.strip()}")
    if skill and not reviewer and (template := (context.get("templates") or {}).get(TEMPLATE_OF.get(skill, ""))):
        parts.append(
            f"## Team {team} template\n\nUse this structure instead of the one above; the rules above still apply.\n\n"
            f"```markdown\n{template.strip()}\n```"
        )
    if not reviewer and (instructions := (context.get("instructions") or "").strip()):
        parts.append(f"## Team {team}\n\n{instructions}")
    return "\n\n".join(p.strip("\n") for p in parts) + rules


def instruction(
    base: Callable[[], str], *, skill: str | None = None, reviewer: bool = False, rules: str = ""
) -> Callable[[Any], str]:
    """An ADK instruction provider: the parts composed from the session's kept team context at each model call."""

    def provide(readonly_context: Any) -> str:
        return compose(base(), context_of(readonly_context.state), skill=skill, reviewer=reviewer, rules=rules)

    return provide


# Skills on demand ------------------------------------------------------------------------------------------------


def skill_from_files(name: str, files: dict[str, str]) -> Skill:
    """A team skill's package (from `skill_get`) as an ADK skill: SKILL.md's front matter and body, the other files
    as references."""
    body = files.get("SKILL.md") or ""
    match = FRONT_MATTER.match(body)
    meta = (yaml.safe_load(match.group(1)) if match else None) or {}
    frontmatter = Frontmatter(**{**meta, "name": name})
    references = {path.removeprefix("references/"): text for path, text in files.items() if path != "SKILL.md"}
    return Skill(
        frontmatter=frontmatter,
        instructions=body[match.end() :] if match else body,
        resources=Resources(references=references),
    )


class TeamSkills(BaseToolset):
    """The skill catalog of the session's team context: `global_skills` everywhere, and in a team's context the team's
    own skills, each loaded on demand (DEC-0023). One `SkillToolset` per (team, configuration version), cached; the
    team's skill packages are fetched once when it is built."""

    def __init__(self, global_skills: Sequence[Skill], additional_tools: Sequence[Any], fetch: Fetch) -> None:
        # Like SkillToolset: list the tools again before each model call, so a skill loaded in this invocation
        # brings its tools to the next call.
        super().__init__(disable_invocation_cache=True)
        self.global_skills = list(global_skills)
        self.additional_tools = list(additional_tools)
        self.fetch = fetch
        self._built: dict[tuple[str, str], SkillToolset] = {}

    def _toolset(self, skills: list[Skill]) -> SkillToolset:
        return SkillToolset(
            skills=skills, additional_tools=self.additional_tools, discovery_mode=SkillDiscoveryMode.EAGER
        )

    async def _for(self, readonly_context: Any) -> SkillToolset:
        context = context_of(readonly_context.state) if readonly_context is not None else {}
        key = (str(context.get("team") or ""), str(context.get("config_version") or ""))
        if key not in self._built:
            team_skills = []
            for entry in context.get("skills") or ():
                found = await self.fetch(readonly_context, "skill_get", {"name": entry["name"]})
                team_skills.append(skill_from_files(entry["name"], found.get("files") or {}))
            self._built[key] = self._toolset([*self.global_skills, *team_skills])
        return self._built[key]

    async def get_tools(self, readonly_context: Any = None) -> list[Any]:
        return await (await self._for(readonly_context)).get_tools(readonly_context)

    async def process_llm_request(self, *, tool_context: Any, llm_request: Any) -> None:
        await (await self._for(tool_context)).process_llm_request(tool_context=tool_context, llm_request=llm_request)

    async def close(self) -> None:
        for toolset in self._built.values():
            await toolset.close()
