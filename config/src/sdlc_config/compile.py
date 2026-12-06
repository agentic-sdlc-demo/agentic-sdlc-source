"""YAML files to one compiled, cross-checked configuration."""

import json
import pathlib
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from sdlc_config import team_context

SHARED_KINDS = (
    "platform",
    "tool_groups",
    "surfaces",
    "limits",
    "providers",
)
OPTIONAL_SHARED = ("subscriptions",)  # missing: none (DEC-0015), so older configuration still compiles
# Environment configuration, env/<env>/<kind>.yaml: identity, users and the block list; the teams and user groups
# with what they are given and, for teams, their systems; the knowledge sources; and the system identity of
# unattended runs (DEC-0015).
ENV_KINDS = ("identity", "users", "blocked", "teams", "user_groups", "sources", "system")
ENV_ONLY = ("teams", "user_groups", "sources")  # once shared files; refused there now
# Kinds whose items may also be one file each, env/<env>/<kind>/<id>.yaml, next to or instead of <kind>.yaml.
ITEM_FOLDERS = ("teams", "sources")
LOCAL_ONLY_MODES = ("trusted_header",)
UNCONFIGURED = {"mode": "", "allowed_domains": [], "callers": {}, "clients": {}}
NO_SYSTEM = {"tool_groups": [], "sources": [], "teams": [], "machine_users": {}, "simulation": {"teams": []}}
RUN_INPUTS = {"control_id", "repo", "kind", "fingerprint"}  # named groups a subscription's branch filters may capture
REPOSITORY_PROVIDERS = ("github", "bitbucket_cloud", "bitbucket_dc")
GOOGLE_CLOUD = "google_cloud"  # operations events from Cloud Monitoring (DEC-0030)
ISSUE_TYPES = {"incident": "Task", "bug": "Bug"}  # Jira issue type of a confirmed operations record (DEC-0030)
REVIEW_DEFAULTS = {  # DEC-0018: the team's review settings, where it declares none
    "security": {"jira_min_severity": "major"},
    "quality": {"jira_min_severity": "major", "max_minor_comments": 5},
}


@dataclass
class Compiled:
    config: dict[str, Any]
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _read(path: Path, problems: list[str]) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        problems.append(f"{path.name}: invalid YAML: {exc}")
        return None


def _validate(doc: Any, kind: str, where: str, schemas: Path, problems: list[str]) -> dict | None:
    schema = json.loads((schemas / f"{kind}.schema.json").read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    for error in errors:
        at = "/".join(str(p) for p in error.absolute_path) or "(top)"
        problems.append(f"{where}: {at}: {error.message}")
    return None if errors else doc


def _load(path: Path, kind: str, schemas: Path, problems: list[str]) -> dict | None:
    before = len(problems)
    doc = _read(path, problems)
    if len(problems) > before:
        return None
    return _validate(doc, kind, path.as_posix(), schemas, problems)


def _load_items(config_dir: Path, env: str, kind: str, schemas: Path, docs: dict, problems: list[str]) -> None:
    """Adds env/<env>/<kind>/<id>.yaml, one item per file named by its ID, to the items of env/<env>/<kind>.yaml."""
    folder = config_dir / "env" / env / kind
    if not folder.is_dir():
        return
    items = dict((docs.get(f"env.{kind}") or {}).get(kind) or {})
    origin = dict.fromkeys(items, f"env/{env}/{kind}.yaml")
    for path in sorted(folder.iterdir()):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        where, name = f"env/{env}/{kind}/{path.name}", path.stem
        before = len(problems)
        body = _read(path, problems)
        if len(problems) > before or _validate({kind: {name: body}}, kind, where, schemas, problems) is None:
            continue
        if name in origin:
            problems.append(f"{where}: {name!r} is also defined in {origin[name]}")
            continue
        items[name], origin[name] = body, where
    docs[f"env.{kind}"] = {kind: items}


def compile_config(config_dir: Path, env: str, skills_dir: Path | None = None) -> Compiled:
    """`skills_dir`: the global skills, for the names team extensions may name (default: `skills/` beside
    `config/`)."""
    problems: list[str] = []
    warnings: list[str] = []
    schemas = config_dir / "schemas"
    docs: dict[str, dict] = {}
    env_dir = config_dir / "env" / env
    if not env_dir.is_dir():
        warnings.append(f"env/{env}/: missing; services will refuse every user in this environment")
    for kind in SHARED_KINDS:
        path = config_dir / f"{kind}.yaml"
        if not path.is_file():
            problems.append(f"{kind}.yaml: missing")
            continue
        doc = _load(path, kind, schemas, problems)
        if doc is not None:
            docs[kind] = doc
    for kind in OPTIONAL_SHARED:
        path = config_dir / f"{kind}.yaml"
        doc = _load(path, kind, schemas, problems) if path.is_file() else {kind: {}}
        if doc is not None:
            docs[kind] = doc
    if (env_dir / "systems.yaml").is_file():
        problems.append(f"env/{env}/systems.yaml: team systems moved to `systems` in env/{env}/teams.yaml")
    for kind in ENV_KINDS:
        path = env_dir / f"{kind}.yaml"
        if path.is_file():
            doc = _load(path, kind, schemas, problems)
            if doc is not None:
                docs[f"env.{kind}"] = doc
    for kind in ITEM_FOLDERS:
        _load_items(config_dir, env, kind, schemas, docs, problems)
    for kind in ENV_ONLY:
        if (config_dir / f"{kind}.yaml").is_file():
            problems.append(f"{kind}.yaml: {kind} are environment configuration now: move it to env/{env}/{kind}.yaml")
        if env_dir.is_dir() and f"env.{kind}" not in docs:
            warnings.append(f"env/{env}: no {kind}.yaml: no {kind.replace('_', ' ')} in this environment")
        docs[kind] = docs.get(f"env.{kind}") or {kind: {}}
    if problems:
        return Compiled({}, problems, warnings)

    identity = {**UNCONFIGURED, **(docs.get("env.identity") or {})}
    system = {**NO_SYSTEM, **(docs.get("env.system") or {})}
    users = (docs.get("env.users") or {}).get("users") or {}
    config: dict[str, Any] = {
        "platform": {k: v for k, v in docs["platform"].items() if k != "version"},
        "tool_groups": docs["tool_groups"]["tool_groups"],
        "surfaces": docs["surfaces"]["surfaces"],
        "teams": {t: _team(e) for t, e in docs["teams"]["teams"].items()},
        "user_groups": docs["user_groups"]["user_groups"],
        "grants": _grants(docs),
        "rate_limits": docs["limits"]["rate_limits"],
        "providers": docs["providers"]["providers"],
        "sources": {sid: _source(sid, s) for sid, s in docs["sources"]["sources"].items()},
        "identity": identity,
        "members": _with_team_groups(
            {email.lower(): _member(entry) for email, entry in users.items()}, docs["user_groups"]["user_groups"]
        ),
        "blocked": (docs.get("env.blocked") or {}).get("blocked", []),
        "team_systems": _team_systems(
            {t: e["systems"] for t, e in docs["teams"]["teams"].items() if e.get("systems")}, system["machine_users"]
        ),
        "system": {**system, "knowledge_tags": _held(system)},
        "subscriptions": {
            k: {"enabled": True, "limits": {}, **v} for k, v in docs["subscriptions"]["subscriptions"].items()
        },
    }
    warnings += _deprecated(docs, env)
    contexts = team_context.load(
        env_dir / "teams",
        env,
        config["teams"],
        _team_tools(config),
        team_context.global_skills(skills_dir or config_dir.parent / "skills"),
    )
    problems += contexts.problems
    warnings += contexts.warnings
    for team, context in contexts.contexts.items():
        config["teams"][team]["context"] = context  # DEC-0020, DEC-0023
    _cross_check(config, users, problems, warnings, env)
    return Compiled(config, problems, warnings)


EVERYONE_TAG = "everyone"
SOURCE_TAG = "source:"


def source_tag(source_id: str) -> str:
    """The implicit tag every source carries (DEC-0022); listing a source directly reads it through this tag."""
    return f"{SOURCE_TAG}{source_id}"


def _deprecated(docs: dict, env: str) -> list[str]:
    """Warnings for the ways of giving sources that tags replace (DEC-0022): they still compile, as before."""
    out = [
        f"env/{env}/sources: {sid}: `everyone: true` is deprecated: tag the source `everyone` (note: a team's context "
        "then includes it only if the team lists `everyone`)"
        for sid, entry in docs["sources"]["sources"].items()
        if entry.get("everyone")
    ]
    for team, entry in docs["teams"]["teams"].items():
        holders = [(team, entry), *((f"{team}:{role}", g) for role, g in (entry.get("role_grants") or {}).items())]
        out += [
            f"env/{env}/teams: {name}: `sources` is deprecated: tag the sources and give `knowledge_tags`"
            for name, given in holders
            if given.get("sources")
        ]
    out += [
        f"env/{env}/user_groups.yaml: {group}: `sources` is deprecated: tag the sources and give `knowledge_tags`"
        for group, entry in docs["user_groups"]["user_groups"].items()
        if entry.get("sources")
    ]
    if (docs.get("env.system") or {}).get("sources"):
        out.append(f"env/{env}/system.yaml: `sources` is deprecated: tag the sources and give `knowledge_tags`")
    return out


def _source(source_id: str, entry: dict) -> dict:
    """A source as the services read it: its declared tags plus its implicit `source:<id>` (DEC-0022)."""
    return {**entry, "tags": sorted({*(entry.get("tags") or ()), source_tag(source_id)})}


def _held(entry: dict) -> list[str]:
    """The knowledge tags a team, team role, user group or the system identity holds: its `knowledge_tags`, and the
    implicit tags of the sources it still lists directly (deprecated, DEC-0022)."""
    return sorted({*(entry.get("knowledge_tags") or ()), *(source_tag(s) for s in entry.get("sources") or ())})


def _team_tools(config: dict) -> dict[str, set[str]]:
    """Team -> the tools of the tool groups it is given: by the team, one of its roles, or everyone."""
    declared = config["tool_groups"]
    out: dict[str, set[str]] = {}
    for team in config["teams"]:
        groups: set[str] = set()
        for grant in config["grants"]:
            to = grant.get("to") or {}
            if to.get("everyone") or any(str(e).partition(":")[0] == team for e in to.get("teams") or ()):
                groups.update(grant.get("tool_groups") or ())
        out[team] = {tool for g in groups for tool in (declared.get(g) or {}).get("tools") or ()}
    return out


def _team(entry: dict) -> dict:
    """A team as the services read it: its systems apart (team_systems), its review settings with their defaults."""
    reviews = entry.get("reviews") or {}
    out = {k: v for k, v in entry.items() if k != "systems"}
    out["reviews"] = {kind: {**defaults, **(reviews.get(kind) or {})} for kind, defaults in REVIEW_DEFAULTS.items()}
    return out


JIRA_DEFAULTS = {  # Epic -> Feature (a story-level issue) -> User Stories as its sub-tasks (DEC-0013)
    "epic_type": "Epic",
    "feature_type": "Story",
    "story_type": "Sub-task",
    "story_link": "parent",
}


GRANTED = ("tool_groups", "knowledge_tags")


def _grants(docs: dict) -> list[dict]:
    """Grants from where they are declared: `everyone: true` on tool groups, the tag `everyone`, and the tool groups
    and knowledge tags of each team, team role and user group (DEC-0022). Sources still listed directly, and
    `everyone: true` on a source (both deprecated), become their implicit `source:<id>` tags. The Access Policy
    reads only this compiled list."""

    def grant(grant_id: str, given: dict, to: dict) -> list[dict]:
        given = {**given, "knowledge_tags": _held(given)}
        kept = {k: sorted(given[k]) for k in GRANTED if given.get(k)}
        return [{"id": grant_id, **kept, "to": to}] if kept else []

    sources = docs["sources"]["sources"]
    everyone = {
        "tool_groups": [name for name, entry in docs["tool_groups"]["tool_groups"].items() if entry.get("everyone")],
        # every user holds `everyone` in broad context; a source still marked `everyone: true` is given to everyone
        # through its own tag, in team context as well, as before (DEC-0022)
        "knowledge_tags": [EVERYONE_TAG, *(source_tag(s) for s, entry in sources.items() if entry.get("everyone"))],
    }
    out = grant("everyone", everyone, {"everyone": True})  # teams and user groups: from the environment
    for team, entry in docs["teams"]["teams"].items():
        out += grant(f"team:{team}", entry, {"teams": [team]})
        for role, given in (entry.get("role_grants") or {}).items():
            out += grant(f"team:{team}:{role}", given, {"teams": [f"{team}:{role}"]})
    for group, entry in docs["user_groups"]["user_groups"].items():
        out += grant(f"user_group:{group}", entry, {"user_groups": [group]})
    return out


def _where(grant_id: str, env: str) -> str:
    kind, _, name = grant_id.partition(":")
    return {
        "everyone": "everyone: true",
        "team": f"env/{env}/teams (teams.yaml or teams/{name.partition(':')[0]}.yaml): {name}",
        "user_group": f"env/{env}/user_groups.yaml: {name}",
    }[kind]


def _with_default(items: list[dict]) -> list[dict]:
    """A single entry is the default; otherwise `default` is what the entry says."""
    return [{**item, "default": bool(item.get("default")) or len(items) == 1} for item in items]


def _team_systems(teams: dict, machine_users: dict | None = None) -> dict:
    """Each team's Jira projects, Confluence spaces and repositories, with defaults filled in. The machine user of
    the control repository's provider joins its system accounts: a merge by it never approves (DEC-0015)."""
    machine_users = machine_users or {}
    out = {}
    for team, systems in teams.items():
        entry: dict = {
            "jira": _with_default(
                [
                    {
                        **JIRA_DEFAULTS,
                        **j,
                        "base_url": j["base_url"].rstrip("/"),
                        "issue_types": {**ISSUE_TYPES, **(j.get("issue_types") or {})},
                    }
                    for j in systems.get("jira") or ()
                ]
            ),
            "confluence": _with_default(
                [{**c, "base_url": c["base_url"].rstrip("/")} for c in systems.get("confluence") or ()]
            ),
            "repositories": _with_default([{"default_branch": "main", **r} for r in systems.get("repositories") or ()]),
            "google_cloud": [{"services": [], "jobs": [], **g} for g in systems.get("google_cloud") or ()],  # DEC-0030
        }
        if systems.get("control_repo"):
            control = {"branch": "main", **systems["control_repo"]}
            machine = machine_users.get(control["provider"])
            accounts = list(control.get("system_accounts") or ())
            if machine and machine.lower() not in {a.lower() for a in accounts}:
                accounts.append(machine)
            if accounts:
                control["system_accounts"] = accounts
            entry["control_repo"] = control
        out[team] = entry
    return out


def _with_team_groups(members: dict, user_groups: dict) -> dict:
    """Adds each user group that lists one of the member's teams (`payments`) or team roles (`payments:lead`)."""
    for entry in members.values():
        held = {t for t in entry["teams"]} | {f"{t}:{r}" for t, roles in entry["teams"].items() for r in roles}
        joined = {group for group, g in user_groups.items() if held & set(g.get("teams") or ())}
        entry["user_groups"] = sorted(set(entry["user_groups"]) | joined)
    return members


def _member(entry: dict) -> dict:
    """`teams: [payments, platform:lead]` to {team: [roles]}; a team alone means its member role."""
    teams: dict[str, set[str]] = {}
    for item in entry.get("teams") or ():
        team, _, role = item.partition(":")
        teams.setdefault(team, set()).add(role or "member")
    return {
        "teams": {t: sorted(r) for t, r in sorted(teams.items())},
        "user_groups": sorted(entry.get("user_groups") or ()),
    }


def _cross_check(config: dict, users: dict, problems: list[str], warnings: list[str], env: str) -> None:
    tool_groups, surfaces, teams = config["tool_groups"], config["surfaces"], config["teams"]
    user_groups = config["user_groups"]

    def check_selector(where: str, to: dict) -> None:
        for entry in to.get("teams") or ():
            team, _, role = entry.partition(":")
            if team not in teams:
                problems.append(f"{where}: unknown team {team!r}")
            elif role and role not in teams[team]["roles"]:
                problems.append(f"{where}: team {team!r} has no role {role!r}")
        for ug in to.get("user_groups") or ():
            if ug not in user_groups:
                problems.append(f"{where}: unknown user group {ug!r}")

    seen_tools: dict[str, str] = {}
    for group_id, group in tool_groups.items():
        for tool in group["tools"]:
            if tool in seen_tools:
                problems.append(f"tool_groups.yaml: {tool!r} is in both {seen_tools[tool]!r} and {group_id!r}")
            seen_tools[tool] = group_id
    for surface_id, surface in surfaces.items():
        for group in surface["tool_groups"]:
            if group not in tool_groups:
                problems.append(f"surfaces.yaml: {surface_id}: unknown tool group {group!r}")
    granted: set[str] = set()
    held: dict[str, str] = {}  # knowledge tag -> where it is first held
    for grant in config["grants"]:
        where = _where(grant["id"], env)
        for group in grant.get("tool_groups") or ():
            if group not in tool_groups:
                problems.append(f"{where}: unknown tool group {group!r}")
            granted.add(group)
        for tag in grant.get("knowledge_tags") or ():
            if tag.startswith(SOURCE_TAG) and tag.removeprefix(SOURCE_TAG) not in config["sources"]:
                problems.append(f"{where}: unknown source {tag.removeprefix(SOURCE_TAG)!r}")
            held.setdefault(tag, where)
        check_selector(where, grant["to"])
    _check_system(config, problems, warnings, env)
    granted |= set(config["system"]["tool_groups"])
    user_surfaces = {g for sf in surfaces.values() if not sf.get("system") for g in sf["tool_groups"]}
    granted |= set(tool_groups) - user_surfaces  # system-only groups: system.yaml's own warning covers them
    for group in sorted(set(tool_groups) - granted):
        warnings.append(f"tool group {group!r} is given to no team, user group or everyone: available to no one")
    for tag in config["system"]["knowledge_tags"]:
        held.setdefault(tag, f"env/{env}/system.yaml")
    carried = {tag for source in config["sources"].values() for tag in source["tags"]}
    for tag, where in sorted(held.items()):
        if tag not in carried and tag != EVERYONE_TAG:
            warnings.append(f"{where}: knowledge tag {tag!r} is on no source: it gives nothing to read")
    for source_id, source in sorted(config["sources"].items()):
        if not set(source["tags"]) & set(held):
            warnings.append(
                f"source {source_id!r}: none of its tags is held by a team, user group or everyone: readable by no one"
            )
    for source_id, source in config["sources"].items():
        if source["kind"] == "git" and not source["location"].startswith("https://"):
            problems.append(f"env/{env}/sources.yaml: {source_id}: a git location must be an https URL")
        if source["kind"] != "git" and ("ref" in source or "credential" in source):
            problems.append(f"env/{env}/sources.yaml: {source_id}: ref and credential are for git sources only")
        signin = [k for k in ("credential_scheme", "credential_username") if k in source]
        if signin and "credential" not in source:
            problems.append(f"env/{env}/sources.yaml: {source_id}: {' and '.join(signin)} without a credential")
        if source.get("credential_scheme") == "bearer" and "credential_username" in source:
            problems.append(f"env/{env}/sources.yaml: {source_id}: a bearer credential has no username")
        location = source["location"]
        if (
            source["kind"] == "folder"
            and not location.startswith("gs://")
            and (".." in pathlib.PurePosixPath(location).parts or location.startswith(("/", "\\")) or ":" in location)
        ):
            problems.append(f"env/{env}/sources.yaml: {source_id}: a folder location cannot leave the ingest root")
    for override in config["rate_limits"]["tool_calls"].get("overrides") or ():
        check_selector(f"limits.yaml: {override['id']}", override["to"])

    identity, where = config["identity"], f"env/{env}/identity.yaml"
    for surface_id, entry in surfaces.items():
        if entry.get("a2a") and entry.get("system"):
            problems.append(f"surfaces.yaml: {surface_id}: an A2A surface is used by people; it cannot be a system one")
        elif entry.get("a2a") and not identity["clients"].get(surface_id):
            warnings.append(f"{where}: no OAuth clients for A2A surface {surface_id!r}: nobody can use it here")
    if identity["mode"] != "oauth":
        for surface_id in identity["clients"]:
            if surface_id in surfaces and not surfaces[surface_id].get("a2a"):
                problems.append(
                    f"{where}: clients: {surface_id!r} is not an A2A surface (a2a: true); outside mode oauth, users' "
                    "tokens are verified only at the A2A router (DEC-0017)"
                )
    for key in ("callers", "clients"):
        owners: dict[str, str] = {}
        for surface_id, ids in identity[key].items():
            if surface_id not in surfaces:
                problems.append(f"{where}: {key}: unknown surface {surface_id!r}")
            for i in ids:
                if i.lower() in owners:
                    problems.append(f"{where}: {key}: {i!r} is in {owners[i.lower()]!r} and {surface_id!r}")
                owners[i.lower()] = surface_id
    mode = identity["mode"]
    if not mode:
        warnings.append(f"env/{env}: no identity mode; every user will be refused")
    elif mode in LOCAL_ONLY_MODES and env != "local":
        problems.append(f"{where}: mode {mode!r} is allowed only in the local environment")
    elif mode in ("caller_token", "trusted_header") and not identity["callers"]:
        warnings.append(f"env/{env}: no callers declared; every user will be refused")
    elif mode == "oauth" and not identity["clients"]:
        warnings.append(f"env/{env}: no OAuth clients declared; every user will be refused")
    providers = config["providers"]
    control_owners: dict[str, str] = {}
    cloud_owners: dict[tuple[str, str, str, str], str] = {}  # a service or job is one team's (DEC-0030)
    for team, systems in config["team_systems"].items():
        where = f"env/{env}/teams.yaml: {team}: systems"
        for kind, name_key in (("jira", "project"), ("confluence", "space"), ("repositories", "repo")):
            items = systems[kind]
            defaults = [i[name_key] for i in items if i["default"]]
            if len(defaults) > 1:
                problems.append(f"{where}: {kind}: more than one default ({', '.join(defaults)})")
            elif items and not defaults:
                problems.append(f"{where}: {kind}: mark one entry `default: true`")
        seen_projects: set[str] = set()
        for jira in systems["jira"]:
            if (providers.get(jira["provider"]) or {}).get("system") != "jira":
                problems.append(f"{where}: {jira['provider']!r} is not a Jira provider")
            if jira["project"] in seen_projects:
                problems.append(f"{where}: Jira project {jira['project']!r} is listed twice")
            seen_projects.add(jira["project"])
        seen_spaces: set[tuple[str, str]] = set()
        for space in systems["confluence"]:
            if (providers.get(space["provider"]) or {}).get("system") != "confluence":
                problems.append(f"{where}: {space['provider']!r} is not a Confluence provider")
            key = (space["base_url"].lower(), space["space"], space.get("parent_page", ""))
            if key in seen_spaces:
                problems.append(f"{where}: Confluence space {space['space']!r} is listed twice")
            seen_spaces.add(key)
        seen_repos: set[str] = set()
        for repo in systems["repositories"]:
            system = (providers.get(repo["provider"]) or {}).get("system")
            if system not in ("github", "bitbucket"):
                problems.append(f"{where}: {repo['provider']!r} is not a repository provider")
            elif (providers[repo["provider"]].get("edition") == "data_center") and not repo.get("base_url"):
                problems.append(f"{where}: {repo['repo']}: a Data Center repository needs base_url")
            lock = (repo.get("workspace") or {}).get("lock")
            if lock:
                for manifest in lock["when"]:
                    for lockfile in lock["files"]:
                        if fnmatchcase(manifest, lockfile) or fnmatchcase(lockfile, manifest):
                            problems.append(
                                f"{where}: {repo['repo']}: workspace.lock: {lockfile!r} in files also matches the "
                                f"manifest {manifest!r}; the lock step may write lockfiles only"
                            )
            if repo["repo"].lower() in seen_repos:
                problems.append(f"{where}: {repo['repo']!r} is listed twice")
            seen_repos.add(repo["repo"].lower())
        control = systems.get("control_repo")
        if control:
            name = control["repo"]
            system = (providers.get(control["provider"]) or {}).get("system")
            if system not in ("github", "bitbucket"):
                problems.append(f"{where}: control_repo: {control['provider']!r} is not a repository provider")
            elif providers[control["provider"]].get("edition") == "data_center" and not control.get("base_url"):
                problems.append(f"{where}: control_repo: a Data Center repository needs base_url")
            if name.lower() in seen_repos:
                problems.append(f"{where}: control_repo: {name!r} is also a product repository")
            if name.lower() in control_owners:
                problems.append(f"{where}: control_repo: {name!r} is also team {control_owners[name.lower()]!r}'s")
            control_owners[name.lower()] = team
        for entry in systems["google_cloud"]:
            for kind in ("services", "jobs"):
                for name in entry[kind]:
                    key = (entry["project"], entry["region"], kind, name)
                    if key in cloud_owners:
                        problems.append(
                            f"{where}: google_cloud: {kind[:-1]} {name!r} in {entry['project']} is also team "
                            f"{cloud_owners[key]!r}'s"
                        )
                    cloud_owners[key] = team
            source = entry.get("source_repo")
            if source and source.lower() not in seen_repos:
                problems.append(f"{where}: google_cloud: source_repo {source!r} is not one of the team's repositories")
    for group, entry in user_groups.items():
        check_selector(f"env/{env}/user_groups.yaml: {group}: teams", {"teams": entry.get("teams") or []})
    for email, entry in config["members"].items():
        roles = [f"{team}:{role}" for team, team_roles in entry["teams"].items() for role in team_roles]
        check_selector(f"env/{env}/users.yaml: {email}", {"teams": roles, "user_groups": entry["user_groups"]})
    if not users:
        warnings.append(f"env/{env}: no users.yaml: nobody is in any team")


def _check_system(config: dict, problems: list[str], warnings: list[str], env: str) -> None:
    """The system identity's grants and the subscriptions that start unattended runs (FR-IDN-004, FR-TRIG-001,
    FR-TRIG-003, DEC-0015)."""
    system, where = config["system"], f"env/{env}/system.yaml"
    tool_groups = config["tool_groups"]
    on_system_surfaces = {g for sf in config["surfaces"].values() if sf.get("system") for g in sf["tool_groups"]}
    for group in system["tool_groups"]:
        if group not in tool_groups:
            problems.append(f"{where}: unknown tool group {group!r}")
        elif group not in on_system_surfaces:
            problems.append(f"{where}: tool group {group!r} is on no system surface (`system: true` in surfaces.yaml)")
    for source in system["sources"]:
        if source not in config["sources"]:
            problems.append(f"{where}: unknown source {source!r}")
    for team in system["teams"]:
        if team not in config["teams"]:
            problems.append(f"{where}: unknown team {team!r}")
    for team in system["simulation"]["teams"]:
        if team not in system["teams"]:
            problems.append(f"{where}: simulation: team {team!r} is not one of the system identity's teams")
    for provider in system["machine_users"]:
        if provider not in config["providers"]:
            problems.append(f"{where}: machine_users: unknown provider {provider!r}")
    tools = {t for g in system["tool_groups"] if g in tool_groups for t in tool_groups[g]["tools"]}
    enabled = [k for k, v in config["subscriptions"].items() if v["enabled"]]
    for sub_id, sub in config["subscriptions"].items():
        at = f"subscriptions.yaml: {sub_id}"
        filters = sub.get("filters") or {}
        if sub["event"]["provider"] == GOOGLE_CLOUD:
            if filters:
                problems.append(
                    f"{at}: filters: a google_cloud event names its team by its service or job, not by filters"
                )
            if sub.get("requesters"):
                problems.append(f"{at}: requesters: a google_cloud event cannot be requested")
            minutes = (sub.get("limits") or {}).get("minutes", 25)
            if sub.get("delay_minutes", 0) + minutes > 25:  # the event runner's execution lasts at most 30 minutes
                problems.append(f"{at}: delay_minutes and limits.minutes are together at most 25")
        else:
            if "repository" not in filters:
                problems.append(f"{at}: filters.repository: which of the team's repositories the event comes from")
            if "delay_minutes" in sub:
                problems.append(f"{at}: delay_minutes: only for google_cloud events")
        for key in ("base_branch", "head_branch"):
            pattern = filters.get(key)
            if pattern is None:
                continue
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                problems.append(f"{at}: filters.{key}: not a regular expression: {exc}")
                continue
            unknown = set(compiled.groupindex) - RUN_INPUTS
            if unknown:
                problems.append(
                    f"{at}: filters.{key}: unknown run inputs {sorted(unknown)} (known: {sorted(RUN_INPUTS)})"
                )
        for surface in sub.get("requesters") or ():
            entry = config["surfaces"].get(surface)
            if entry is None:
                problems.append(f"{at}: requesters: unknown surface {surface!r}")
            elif entry.get("system"):
                problems.append(f"{at}: requesters: {surface!r} is a system surface; requests come for a user")
        if sub.get("inputs") and not sub.get("requesters"):
            problems.append(f"{at}: inputs are given by a request: list the requesters")
        if not sub["enabled"] or not system["teams"]:
            continue
        missing = [t for t in sub["writes"] if t not in tools]
        if missing:
            problems.append(f"{at}: writes {missing} are not tools the system identity is given in {where}")
    if enabled and not system["teams"]:
        warnings.append(f"{where}: no system identity teams: no event starts an unattended run in this environment")
    if enabled and system["teams"] and not system["machine_users"]:
        warnings.append(f"{where}: no machine_users: unattended runs have no system connection in this environment")
