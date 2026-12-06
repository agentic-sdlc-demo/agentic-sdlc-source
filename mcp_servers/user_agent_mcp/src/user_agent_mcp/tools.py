"""The tools user_agent_mcp serves. Which of them a caller sees and may call is decided by the Access Policy
from the active configuration; nothing here names a role, team or tool group (FR-AUTHZ-001)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import sdlc_artifacts
from sdlc_logging import audit

from user_agent_mcp import control, records, systems
from user_agent_mcp.errors import ToolError

if TYPE_CHECKING:
    from user_agent_mcp.platform import Caller, Platform

Handler = Callable[["Platform", "Caller", dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    write: bool = False
    http_only: bool = False  # served on the HTTP API only, never listed or callable over MCP


def _schema(properties: dict[str, Any] | None = None, required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


NAME = {"type": "string", "description": "The artifact's name: letters, digits, '.', '_' or '-'."}
PROVIDER = {"type": "string", "description": "A connection provider declared in configuration, for example github."}


def _str(args: dict[str, Any], key: str, required: bool = True) -> str | None:
    value = args.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value:
        raise ToolError("invalid_argument", f"{key} must be a non-empty string")
    return value


def _provider(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> tuple[str, dict]:
    provider = _str(args, "provider")
    providers = caller.bundle.config.get("providers") or {}
    if provider not in providers:
        raise ToolError("unknown_provider", f"unknown provider; one of {', '.join(sorted(providers))}")
    return provider, providers[provider]


# Identity ------------------------------------------------------------------------------------------------


async def whoami(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    who = caller.identity
    return {
        "user_id": who.user_id,
        "email": who.email,
        "domain": who.domain,
        **caller.memberships.describe(),
        "access": caller.policy.describe(),
    }


def _team_context(caller: "Caller") -> dict[str, Any]:
    """The compiled context of the call's team (DEC-0020, DEC-0023); empty without a team scope."""
    team = caller.policy.team
    if not team:
        return {}
    return ((caller.bundle.config.get("teams") or {}).get(team) or {}).get("context") or {}


async def team_context(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """The team's instructions addendum, skill extensions, document templates and skill catalog, for the call's team
    only (DEC-0020, DEC-0023). Without a team scope the context is empty: never another team's."""
    context = _team_context(caller)
    return {
        "team": caller.policy.team,
        "config_version": caller.bundle.version,
        "instructions": context.get("instructions") or "",
        "extensions": dict(context.get("extensions") or {}),
        "templates": dict(context.get("templates") or {}),
        "skills": [
            {"name": name, "description": skill["description"], "tools": list(skill.get("tools") or [])}
            for name, skill in sorted((context.get("skills") or {}).items())
        ],
    }


async def skill_get(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """A team skill's package (its SKILL.md and reference files), only for a skill of the call's team, in that team's
    context (DEC-0023). Any other name is not found."""
    name = _str(args, "name")
    skill = (_team_context(caller).get("skills") or {}).get(name)
    if skill is None:
        raise ToolError("not_found", "no such skill in this team's context")
    return {"name": name, "team": caller.policy.team, "config_version": caller.bundle.version, "files": skill["files"]}


# Knowledge (DEC-0011, DEC-0022) ------------------------------------------------------------------------

MODES = ("hybrid", "vector", "keyword")


def _scope(caller: "Caller") -> dict[str, Any]:
    """The filter attribute: the knowledge tags the effective policy lets this user read here (DEC-0022). No
    argument widens it."""
    return {"tags": sorted(caller.policy.knowledge_tags)}


def _narrowed(found: Any, held: set[str]) -> Any:
    """knowledge_mcp's answer with every record's `tags` narrowed to the caller's own, so no tag the caller does not
    hold is revealed."""
    if isinstance(found, list):
        return [_narrowed(x, held) for x in found]
    if not isinstance(found, dict):
        return found
    return {
        k: [x for x in v if x in held] if k == "tags" and isinstance(v, list) else _narrowed(v, held)
        for k, v in found.items()
    }


def _int_arg(args: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ToolError("invalid_argument", f"{key} must be an integer from {low} to {high}")
    return value


async def _knowledge(platform: "Platform", caller: "Caller", tool: str, args: dict[str, Any]) -> dict[str, Any]:
    if platform.knowledge is None:
        raise ToolError("knowledge_unavailable", "knowledge search is not configured here")
    found = await platform.knowledge.call(tool, {**args, "filter": _scope(caller)})
    return _narrowed(found, set(caller.policy.knowledge_tags))


async def knowledge_search(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    query = _str(args, "query")
    mode = args.get("mode", "hybrid")
    if mode not in MODES:
        raise ToolError("invalid_argument", f"mode must be one of {', '.join(MODES)}")
    found = await _knowledge(
        platform, caller, "knowledge_search", {"query": query, "mode": mode, "limit": _int_arg(args, "limit", 8, 1, 20)}
    )
    return {"team": caller.policy.team, "sources": sorted(caller.policy.sources), "results": found.get("results", [])}


async def knowledge_graph(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    entity, name = _str(args, "entity", required=False), _str(args, "name", required=False)
    if not entity and not name:
        raise ToolError("invalid_argument", "give a name or an entity ID")
    body: dict[str, Any] = {"depth": _int_arg(args, "depth", 1, 1, 2)}
    body |= {"entity": entity} if entity else {"name": name}
    found = await _knowledge(platform, caller, "knowledge_graph", body)
    out = {"team": caller.policy.team, **{k: found.get(k, []) for k in ("seeds", "nodes", "edges")}}
    if isinstance(found.get("hint"), str) and found["hint"]:
        out["hint"] = found["hint"]
    return out


async def knowledge_read(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    ref, path = _str(args, "id", required=False), _str(args, "path", required=False)
    if bool(ref) == bool(path):
        raise ToolError("invalid_argument", "give either id (a knowledge_search result) or path")
    body = {"id": ref} if ref else {"path": path}
    source = _str(args, "source", required=False)
    if source and path:
        body["source"] = source
    return {"team": caller.policy.team, **await _knowledge(platform, caller, "knowledge_read", body)}


async def knowledge_sources(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    return {"team": caller.policy.team, **await _knowledge(platform, caller, "knowledge_sources", {})}


# Artifacts -----------------------------------------------------------------------------------------------


async def artifact_list(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """The user's own artifacts, then the team artifacts of every team the user is in, each marked with its team
    (FR-ART-002, DEC-0030)."""
    found = list(platform.artifacts.list(caller.identity.user_id))
    for team in sorted(caller.memberships.teams):
        found.extend(platform.team_artifacts.list(team))
    return {"artifacts": found}


async def artifact_read(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    version = args.get("version")
    if version is not None and (not isinstance(version, int) or isinstance(version, bool) or version < 1):
        raise ToolError("invalid_argument", "version must be a positive integer")
    name = _str(args, "name")
    team = _str(args, "team", required=False)
    if team is None:
        return platform.artifacts.read(caller.identity.user_id, name, version)
    return _read_team_artifact(platform, caller, team, name, version)


def _read_team_artifact(platform: "Platform", caller: "Caller", team: str, name: str, version: int | None) -> dict:
    """A team artifact, for a member of the team only; anyone else is answered as not found (FR-AUTHZ-008). Every
    read is audited with the user and the team, never the artifact's name or content."""
    fields = {"artifact_team": team if sdlc_artifacts.TEAM.match(team) else "invalid", **caller.audit_fields()}
    if team not in caller.memberships.teams:
        audit("artifact.team_read", decision="deny", reason="not_a_team_member", **fields)
        raise ToolError("not_found", "no such artifact")
    try:
        found = platform.team_artifacts.read(team, name, version)
    except sdlc_artifacts.Invalid as exc:
        raise ToolError("invalid_name", str(exc)) from None
    except sdlc_artifacts.NotFound:
        audit("artifact.team_read", decision="allow", outcome="not_found", **fields)
        raise ToolError("not_found", "no such artifact") from None
    audit("artifact.team_read", decision="allow", outcome="ok", **fields)
    return found


async def artifact_save(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    limits = (caller.bundle.config.get("platform") or {}).get("artifacts") or {}
    content = args.get("content")
    if not isinstance(content, str):
        raise ToolError("invalid_argument", "content must be a string")
    return platform.artifacts.save(
        caller.identity.user_id,
        _str(args, "name"),
        content,
        _str(args, "content_type", required=False) or "text/markdown",
        allowed_types=list(limits.get("content_types") or []),
        max_bytes=int(limits.get("max_bytes") or 0),
        lineage={
            "run_id": _str(args, "run_id", required=False) or caller.run_id,
            "step": _str(args, "step", required=False) or caller.step,
            "workflow_version": _str(args, "workflow_version", required=False),
        },
        classification=_str(args, "classification", required=False) or "internal",
    )


async def artifact_delete(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    if args.get("team") is not None:  # a team artifact is never deleted by a user (DEC-0030)
        raise ToolError("not_allowed", "a team artifact cannot be deleted; it expires 30 days after its last update")
    return platform.artifacts.delete(caller.identity.user_id, _str(args, "name"))


# Connections ---------------------------------------------------------------------------------------------


async def connection_list(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    providers = caller.bundle.config.get("providers") or {}
    return {
        "connections": platform.connections.list(caller.identity.user_id, providers),
        "providers": {
            pid: {"name": p["name"], "system": p["system"], "edition": p["edition"]}
            for pid, p in sorted(providers.items())
        },
    }


async def connection_start(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    provider, config = _provider(platform, caller, args)
    if not platform.settings.sdlc_ui_url:
        raise ToolError("unavailable", "no secure entry page is configured in this environment")
    return {
        "provider": provider,
        "name": config["name"],
        "entry_url": f"{platform.settings.sdlc_ui_url}/connections/{provider}",
        "instructions": "Open the link and enter the token there. Never paste a token into the conversation.",
    }


async def connection_save(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Signs in with the token first: a token the provider refuses is not stored. One that cannot be checked here
    (no site to test against, the server unreachable) is stored as untested."""
    from sdlc_connectors import Credential

    provider, config = _provider(platform, caller, args)
    secret, account = args.get("secret"), _str(args, "account", required=False)
    base_url = _str(args, "base_url", required=False)
    if not isinstance(secret, str) or not secret.strip() or len(secret) > 4096:
        raise ToolError("invalid_secret", "the secret must be 1-4096 characters")
    if config["edition"] == "data_center" and (not base_url or not base_url.startswith("https://")):
        raise ToolError("invalid_base_url", "a Data Center connection needs its server's https:// URL")
    if config["system"] == "jira" and config["edition"] == "cloud" and not account:
        raise ToolError("account_required", "a Jira Cloud token signs in with your Atlassian account email: give it")
    test_url = base_url if config["edition"] == "data_center" else config.get("base_url")
    checked = await systems.sign_in(caller, provider, Credential(secret, account), test_url)
    if checked["status"] == "refused":
        raise ToolError(
            "invalid_token", f"{config['name']} did not accept this token ({checked['reason']}); nothing was saved"
        )
    saved = platform.connections.save(caller.identity.user_id, provider, config, secret, account, base_url)
    return {**saved, **checked}


async def connection_revoke(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    provider, _ = _provider(platform, caller, args)
    return platform.connections.revoke(caller.identity.user_id, provider)


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool("whoami", "Show who you are: your user ID, teams, user groups and what you may use.", _schema(), whoami),
        Tool(
            "team_context",
            "The run's team's instructions addendum, skill extensions, document templates and skill catalog (empty "
            "outside a team's context).",
            _schema(),
            team_context,
        ),
        Tool(
            "skill_get",
            "The package of one of the run's team's own skills, by name, to load it.",
            _schema(
                {"name": {"type": "string", "description": "The team skill's name, from team_context."}}, ("name",)
            ),
            skill_get,
        ),
        Tool(
            "artifact_list",
            "List your own artifacts with their versions, and the team artifacts of your teams (such as incident and "
            "bug records), each marked with its team.",
            _schema(),
            artifact_list,
        ),
        Tool(
            "artifact_read",
            "Read one of your artifacts, or with team one of that team's artifacts; the latest version unless a "
            "version is given.",
            _schema(
                {
                    "name": NAME,
                    "version": {"type": "integer", "minimum": 1},
                    "team": {
                        "type": "string",
                        "description": "The team of a team artifact, as artifact_list marks it.",
                    },
                },
                ("name",),
            ),
            artifact_read,
        ),
        Tool(
            "artifact_save",
            "Save an artifact, or a new version of it. Artifacts are deleted 7 days after they are written.",
            _schema(
                {
                    "name": NAME,
                    "content": {"type": "string"},
                    "content_type": {"type": "string", "description": "Default text/markdown."},
                    "run_id": {"type": "string"},
                    "step": {"type": "string"},
                    "workflow_version": {"type": "string"},
                    "classification": {"type": "string", "description": "Default internal."},
                },
                ("name", "content"),
            ),
            artifact_save,
            write=True,
        ),
        Tool(
            "artifact_delete",
            "Delete one of your artifacts with all its versions.",
            _schema({"name": NAME}, ("name",)),
            artifact_delete,
            write=True,
        ),
        Tool(
            "connection_list",
            "List your connections to downstream systems and the providers you can connect.",
            _schema(),
            connection_list,
        ),
        Tool(
            "connection_start",
            "Get the link to the secure page where you add or replace a connection's token. Tokens are never "
            "entered in the conversation.",
            _schema({"provider": PROVIDER}, ("provider",)),
            connection_start,
        ),
        Tool(
            "connection_revoke",
            "Remove one of your connections; it stops being used at once.",
            _schema({"provider": PROVIDER}, ("provider",)),
            connection_revoke,
            write=True,
        ),
        Tool(
            "connection_save",
            "Save a connection secret (secure entry page only).",
            _schema(
                {
                    "provider": PROVIDER,
                    "secret": {"type": "string"},
                    "account": {"type": "string"},
                    "base_url": {"type": "string"},
                },
                ("provider", "secret"),
            ),
            connection_save,
            write=True,
            http_only=True,
        ),
        Tool(
            "connection_test",
            "Check that one of your connections signs in, and as whom. The token is never shown.",
            _schema({"provider": PROVIDER}, ("provider",)),
            systems.connection_test,
        ),
        Tool(
            "team_systems",
            "The Jira projects, Confluence spaces, repositories (each list with its default) and control repository "
            "of your teams, or of this run's team.",
            _schema(),
            systems.team_systems,
        ),
        Tool(
            "jira_get_issue",
            "Read a Jira issue of your team's project with your own connection; a feature comes with its stories.",
            _schema({"key": {"type": "string", "description": "A Jira issue key, such as PAY-12."}}, ("key",)),
            systems.jira_get_issue,
        ),
        Tool(
            "jira_search",
            "Find issues in your team's Jira project by words, issue type or status.",
            _schema(
                {
                    "text": {"type": "string"},
                    "issue_type": {"type": "string", "description": "For example Feature or User Story."},
                    "status": {"type": "string", "description": "A status name, such as To Do."},
                    "open_only": {"type": "boolean", "description": "Only issues not in a done status."},
                }
            ),
            systems.jira_search,
        ),
        Tool(
            "jira_create_feature",
            "Create the feature and its user stories in one of the run's team's Jira projects, as you, from a "
            "feature.md approved in chat on the team's control repository (feature_open). The keys "
            "are recorded there. Refused while the feature is not approved, once it is already in Jira, and when the "
            "project already has an issue of the feature's type with the same summary.",
            _schema(
                {
                    "control_id": {
                        "type": "string",
                        "description": "The published feature, such as F-20261125-refunds.",
                    },
                    "project": {
                        "type": "string",
                        "description": "A Jira project key of the run's team; its default project if left out.",
                    },
                    "epic": {
                        "type": "object",
                        "description": "The feature's epic: an existing one by key, or one to create (create: true) "
                        "with its summary and description, only when the user confirmed it.",
                        "properties": {
                            "key": {"type": "string"},
                            "summary": {"type": "string"},
                            "description": {"type": "string"},
                            "create": {"type": "boolean"},
                        },
                    },
                    "feature": {
                        "type": "object",
                        "properties": {
                            "summary": {"type": "string"},
                            "description": {"type": "string"},
                            "estimate": {"type": "string", "enum": ["XS", "S", "M", "L", "XL"]},
                            "estimate_note": {
                                "type": "string",
                                "description": "Such as: about 2-3 weeks for one team.",
                            },
                        },
                        "required": ["summary"],
                    },
                    "stories": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "summary": {"type": "string"},
                                "description": {"type": "string"},
                                "story_points": {"type": "integer", "enum": [1, 2, 3, 5, 8, 13]},
                            },
                            "required": ["summary"],
                        },
                    },
                },
                ("control_id", "epic", "feature", "stories"),
            ),
            systems.jira_create_feature,
            write=True,
        ),
        Tool(
            "jira_link_design",
            "Link a design specification approved on the team's control repository to its Jira feature; recorded "
            "there.",
            _schema({"control_id": {"type": "string"}}, ("control_id",)),
            systems.jira_link_design,
            write=True,
        ),
        Tool(
            "feature_open",
            "Open the feature the user approved in chat: its branch agentic-sdlc/feature/<control-id> on the team's "
            "control repository, with feature.md and the approval recorded. Returns an already open feature of the "
            "same control ID or name instead of a second one. Only after the user's approval in chat.",
            _schema(
                {
                    "content": {"type": "string", "description": "The feature and stories as approved (Markdown)."},
                    "summary": {"type": "string", "description": "A few words naming the feature, for its ID."},
                    "epic": {"type": "string", "description": "The epic's key, when known."},
                    "control_id": {"type": "string", "description": "An already opened feature, to reuse it."},
                }
            ),
            control.feature_open,
            write=True,
        ),
        Tool(
            "feature_targets",
            "Record the approved feature's target repositories (the team's default when none is named) on its "
            "branch. No branch is opened on them; the implementation does that after the feature is merged.",
            _schema(
                {"control_id": {"type": "string"}, "repositories": {"type": "array", "items": {"type": "string"}}},
                ("control_id",),
            ),
            control.feature_targets,
            write=True,
        ),
        Tool(
            "control_publish",
            "Commit the design specification (kind design) the user approved in chat to the feature's branch on "
            "the run's team's control repository, as you, with the approval recorded. Only after the user's "
            "approval in chat.",
            _schema(
                {
                    "kind": {"type": "string", "enum": ["design"]},
                    "content": {"type": "string", "description": "The artifact's Markdown, without front matter."},
                    "control_id": {"type": "string", "description": "The approved feature it is for."},
                    "jira_keys": {"type": "array", "items": {"type": "string"}},
                    "knowledge_tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "The knowledge tags of the sources the design was grounded in (its "
                        "Knowledge tags row); only the team's are kept.",
                    },
                },
                ("kind", "content", "control_id"),
            ),
            control.control_publish,
            write=True,
        ),
        Tool(
            "plan_publish",
            "Commit plan-<repo>.md for one target repository, approved by the user in chat, to the feature's branch "
            "on the team's control repository, as you. Only for an approved design and after the user's approval in "
            "chat.",
            _schema(
                {
                    "control_id": {"type": "string", "description": "The feature's control ID."},
                    "repo": {"type": "string", "description": "The target repository (owner/name)."},
                    "content": {"type": "string", "description": "The plan's Markdown."},
                },
                ("control_id", "repo", "content"),
            ),
            control.plan_publish,
            write=True,
        ),
        Tool(
            "feature_finalize",
            "Only when the user says the plan is final: open the feature's pull request, [agentic-sdlc] <summary>, "
            "from its branch into main, as you, once the feature, the design and every target repository's plan "
            "are approved there. An open one is returned instead. A person merging it approves the feature.",
            _schema(
                {
                    "control_id": {"type": "string"},
                    "description": {
                        "type": "string",
                        "maxLength": 20_000,
                        "description": "The pull request text: what the feature delivers, its review findings and "
                        "what the user decided.",
                    },
                },
                ("control_id",),
            ),
            control.feature_finalize,
            write=True,
        ),
        Tool(
            "record_status",
            "Where an incident or bug record of the run's team stands (DEC-0030): the record (kind, state, Jira key) "
            "and its pull request on the control repository: not published, open, or merged (with its number).",
            _schema(
                {"fingerprint": {"type": "string", "description": "The record's fingerprint (its artifact name)."}},
                ("fingerprint",),
            ),
            records.record_status,
        ),
        Tool(
            "record_publish",
            "Only after the user confirmed an incident or bug record in chat: commit it as the user to the team's "
            "control repository and open its pull request into main. Merging it approves the record's one Jira issue. "
            "The user may change the kind, the title or the text.",
            _schema(
                {
                    "fingerprint": {"type": "string"},
                    "kind": {"type": "string", "enum": ["incident", "bug"]},
                    "title": {"type": "string", "maxLength": 150},
                    "content": {"type": "string", "description": "The record's Markdown as the user approved it."},
                },
                ("fingerprint",),
            ),
            records.record_publish,
            write=True,
        ),
        Tool(
            "control_pull_requests",
            "List the open pull requests on the run's team's control repository, with the feature (control ID) and "
            "artifact each is for. Check it before publishing: a similar pull request may already be open.",
            _schema(),
            control.control_pull_requests,
        ),
        Tool(
            "control_status",
            "Whether a feature's artifacts (feature.md, design.md, each plan) are approved in chat or merged into "
            "main on the run's team's control repository, the state of the feature's pull request, what has been "
            "written from them, and on request their text. Give the control ID or the Jira key of a feature created "
            "from it.",
            _schema(
                {
                    "control_id": {"type": "string"},
                    "jira_key": {"type": "string"},
                    "include_content": {"type": "boolean"},
                }
            ),
            control.control_status,
        ),
        Tool(
            "repo_pull_requests",
            "List the open pull requests of one of your team's repositories (its default when none is named). Check "
            "it before raising a pull request there: a similar one may already be open.",
            _schema({"repo": {"type": "string", "description": "owner/name of one of your team's repositories."}}),
            systems.repo_pull_requests,
        ),
        Tool(
            "repo_list",
            "List a folder of one of your team's repositories.",
            _schema(
                {
                    "repo": {
                        "type": "string",
                        "description": "owner/name of one of your team's repositories (team_systems).",
                    },
                    "path": {"type": "string"},
                    "ref": {"type": "string"},
                },
                ("repo",),
            ),
            systems.repo_list,
        ),
        Tool(
            "repo_read_file",
            "Read a file of one of your team's repositories.",
            _schema(
                {
                    "repo": {
                        "type": "string",
                        "description": "owner/name of one of your team's repositories (team_systems).",
                    },
                    "path": {"type": "string"},
                    "ref": {"type": "string"},
                },
                ("repo", "path"),
            ),
            systems.repo_read_file,
        ),
        Tool(
            "knowledge_search",
            "Search the knowledge sources you may read (in a team's run: that team's sources) by meaning, keyword "
            "or both. Each result has its source, a link to the original and the matching text.",
            _schema(
                {
                    "query": {"type": "string", "description": "What to look for, in words."},
                    "mode": {"type": "string", "enum": list(MODES), "description": "Default hybrid."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Default 8."},
                },
                ("query",),
            ),
            knowledge_search,
        ),
        Tool(
            "knowledge_graph",
            "Explore the knowledge graph around an entity, found by name or ID: files, sections, code symbols "
            "and concepts, and how they link, within the sources you may read.",
            _schema(
                {
                    "name": {
                        "type": "string",
                        "description": "One to three words of an entity's name, e.g. a concept, component or file "
                        "(“task list”, “refund service”). Every word must appear; fewer words find more.",
                    },
                    "entity": {
                        "type": "string",
                        "description": "An entity ID, the id of a knowledge_search result, or a file path.",
                    },
                    "depth": {"type": "integer", "minimum": 1, "maximum": 2, "description": "Default 1."},
                },
            ),
            knowledge_graph,
        ),
        Tool(
            "knowledge_read",
            "Read a whole file, or the section around a knowledge_search result, when a result's text is not "
            "enough. Within the sources you may read.",
            _schema(
                {
                    "id": {"type": "string", "description": "The id of a knowledge_search result."},
                    "path": {"type": "string", "description": "A file's path, as results show it."},
                    "source": {"type": "string", "description": "With path: the source ID, when several have it."},
                },
            ),
            knowledge_read,
        ),
        Tool(
            "knowledge_sources",
            "List the knowledge sources you may read here: what each holds, its tags and when it was last ingested.",
            _schema({}),
            knowledge_sources,
        ),
    )
}
