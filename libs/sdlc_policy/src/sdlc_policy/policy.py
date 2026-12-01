"""Effective policy and per-call decisions."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sdlc_directory import Memberships

DEFAULT_DENY = "default-deny"
EVERYONE_TAG = "everyone"
SOURCE_TAG = "source:"


class NotATeamMember(Exception):
    """A team run was asked for a team the user is not in."""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule: str
    reason: str = ""


def matches(to: Mapping[str, Any], memberships: Memberships) -> bool:
    """Whether a grant's `to` selector covers this user."""
    if to.get("everyone"):
        return True
    for entry in to.get("teams") or ():
        team, _, role = str(entry).partition(":")
        roles = memberships.teams.get(team)
        if roles and (not role or role in roles):
            return True
    return bool(memberships.user_groups & set(to.get("user_groups") or ()))


def _names_team(to: Mapping[str, Any], team: str) -> bool:
    return bool(to.get("everyone")) or any(str(e).partition(":")[0] == team for e in to.get("teams") or ())


@dataclass(frozen=True)
class EffectivePolicy:
    surface: str
    team: str | None
    config_version: str
    tools: Mapping[str, str]  # allowed tool -> the rule that allows it
    tool_groups: Mapping[str, str]  # allowed tool group -> the grant that allows it
    sources: Mapping[str, str] = field(default_factory=dict)  # readable knowledge source -> the grant (DEC-0011)
    origin: str | None = None  # the surface a forwarded session came from, when it narrows this one (DEC-0017)
    knowledge_tags: Mapping[str, str] = field(default_factory=dict)  # readable knowledge tag -> the grant (DEC-0022)

    def authorize(self, tool: str) -> Decision:
        rule = self.tools.get(tool)
        if rule is None:
            return Decision(False, DEFAULT_DENY, "not_allowed")
        return Decision(True, rule)

    def describe(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            **({"origin_surface": self.origin} if self.origin else {}),
            "team": self.team,
            "config_version": self.config_version,
            "tool_groups": sorted(self.tool_groups),
            "tools": sorted(self.tools),
            "sources": sorted(self.sources),
            "knowledge_tags": sorted(self.knowledge_tags),
        }


def _grant_tags(grant: Mapping[str, Any]) -> list[str]:
    """A grant's knowledge tags; a bundle compiled before DEC-0022 names sources, read through their own tags."""
    return [*(grant.get("knowledge_tags") or ()), *(f"{SOURCE_TAG}{s}" for s in grant.get("sources") or ())]


def _source_tags(source_id: str, source: Mapping[str, Any]) -> set[str]:
    return set(source.get("tags") or ()) | {f"{SOURCE_TAG}{source_id}"}


def _readable_sources(config: Mapping[str, Any], tags: Mapping[str, str]) -> dict[str, str]:
    """Sources carrying one of the readable tags -> the grant and tag that make them readable."""
    out: dict[str, str] = {}
    for source_id, source in sorted((config.get("sources") or {}).items()):
        for tag in sorted(_source_tags(source_id, source) & set(tags)):
            out[source_id] = f"{tags[tag]}/tag:{tag}"
            break
    return out


def _knowledge_tags(config: Mapping[str, Any], memberships: Memberships, team: str | None) -> dict[str, str]:
    """Readable knowledge tags (DEC-0022). Broad context: every tag of the user's grants, `everyone` included. Team
    context: those also given to the team (or everyone, as for tool groups), except `everyone`, which only a team
    that lists it brings into its context."""
    grants = [{**g, "knowledge_tags": _grant_tags(g)} for g in config.get("grants") or ()]
    tags = _granted({"grants": grants}, memberships, team, "knowledge_tags")
    if team is not None and EVERYONE_TAG in tags:
        listed = any(
            EVERYONE_TAG in g["knowledge_tags"]
            and not (g.get("to") or {}).get("everyone")
            and _names_team(g["to"], team)
            for g in grants
        )
        if not listed:
            del tags[EVERYONE_TAG]
    return tags


def _granted(config: Mapping[str, Any], memberships: Memberships, team: str | None, kind: str) -> dict[str, str]:
    """Tool group or source (`kind` is the grant's key) -> first grant that gives it to this user (and, for a
    team run, to the team)."""
    personal: dict[str, str] = {}
    team_wide: set[str] = set()
    for grant in config.get("grants") or ():
        to = grant.get("to") or {}
        for item in grant.get(kind) or ():
            if matches(to, memberships):
                personal.setdefault(item, f"grant:{grant['id']}")
            if team is not None and _names_team(to, team):
                team_wide.add(item)
    if team is None:
        return personal
    return {item: rule for item, rule in personal.items() if item in team_wide}


def effective_policy(
    config: Mapping[str, Any],
    config_version: str,
    surface: str,
    memberships: Memberships,
    team: str | None = None,
    origin: str | None = None,
) -> EffectivePolicy:
    """`origin`: the surface the session came from, named by a forwarding caller (an A2A surface behind the router,
    DEC-0017). Only tool groups on both surfaces remain: an origin narrows the caller's surface and never widens it."""
    if team is not None and team not in memberships.teams:
        raise NotATeamMember(team)
    if ((config.get("surfaces") or {}).get(surface) or {}).get("system"):
        return EffectivePolicy(surface, team, config_version, {}, {}, {})  # users never act on a system surface
    granted = _granted(config, memberships, team, "tool_groups")
    knowledge_tags = _knowledge_tags(config, memberships, team)
    sources = _readable_sources(config, knowledge_tags)
    surface_groups = set(((config.get("surfaces") or {}).get(surface) or {}).get("tool_groups") or ())
    if origin is not None and origin != surface:
        surface_groups &= set(((config.get("surfaces") or {}).get(origin) or {}).get("tool_groups") or ())
    tool_groups = {g: rule for g, rule in granted.items() if g in surface_groups}
    tools: dict[str, str] = {}
    declared = config.get("tool_groups") or {}
    for group, rule in sorted(tool_groups.items()):
        for tool in (declared.get(group) or {}).get("tools") or ():
            tools.setdefault(tool, f"{rule}/tool_group:{group}/surface:{surface}")
    return EffectivePolicy(
        surface,
        team,
        config_version,
        tools,
        tool_groups,
        sources,
        origin if origin != surface else None,
        knowledge_tags,
    )


SYSTEM_GRANT = "grant:system"


def system_policy(config: Mapping[str, Any], config_version: str, surface: str, team: str) -> EffectivePolicy:
    """The system identity's policy for an unattended run on one team's systems (FR-IDN-004, DEC-0015): only what
    `system` in the compiled configuration gives it, only on a surface marked `system`, and only for its teams.
    Grants to everyone are for users and never reach it."""
    system = config.get("system") or {}
    if team not in (system.get("teams") or ()):
        raise NotATeamMember(team)
    declared_surface = (config.get("surfaces") or {}).get(surface) or {}
    if not declared_surface.get("system"):
        return EffectivePolicy(surface, team, config_version, {}, {}, {})
    on_surface = set(declared_surface.get("tool_groups") or ())
    groups = {g: SYSTEM_GRANT for g in system.get("tool_groups") or () if g in on_surface}
    declared = config.get("tool_groups") or {}
    tools: dict[str, str] = {}
    for group in sorted(groups):
        for tool in (declared.get(group) or {}).get("tools") or ():
            tools.setdefault(tool, f"{SYSTEM_GRANT}/tool_group:{group}/surface:{surface}")
    knowledge_tags = {tag: SYSTEM_GRANT for tag in _grant_tags(system)}  # `everyone` only if listed
    sources = _readable_sources(config, knowledge_tags)
    return EffectivePolicy(surface, team, config_version, tools, groups, sources, None, knowledge_tags)
