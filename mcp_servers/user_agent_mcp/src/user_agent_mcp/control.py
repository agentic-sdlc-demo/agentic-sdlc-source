"""The run's team's control repository (DEC-0012, DEC-0018, FR-SDLC-001, FR-SDLC-013).

A feature the user approves in chat gets one branch, `agentic-sdlc/feature/<control-id>`, on the control
repository. Its `feature.md`, `design.md` and each `plan-<repo>.md` are committed there as the user once the user
approves them in chat, with the approval (who and when) written in their front matter by this server; the Jira items
follow the feature's approval with no pull request. When the plan is final, `feature_finalize` opens the feature's
one pull request, `[agentic-sdlc] <feature summary>`, into main; a person merging it approves the feature for
implementation, which ci_workflow_agent does. Every write is recorded in the feature's `links.yaml` on its branch.

The checks are made by this server, never by the agent: which repository is the team's (configuration), where an
artifact lives, its front matter, and whether it is approved.
"""

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sdlc_connectors import ConnectorError, repository
from sdlc_control import (
    BRANCH_PREFIX,
    CONTROL_ID,
    FRONT_MATTER,
    KINDS,
    MAX_ARTIFACT,
    ControlError,
    ControlRepository,
    commit_approved,
    feature_branch,
    front_matter,
    jira_keys,
    open_feature,
    path_of,
    plan_kind,
)
from sdlc_control import now as _now
from sdlc_control import targets as _targets
from sdlc_control import with_front_matter as _with_front_matter

from user_agent_mcp.errors import ToolError

if TYPE_CHECKING:
    from user_agent_mcp.platform import Caller, Platform

__all__ = ["CONTROL_ID", "Control", "feature_branch", "path_of"]


def _check_id(control_id: Any) -> str:
    if not isinstance(control_id, str) or not CONTROL_ID.match(control_id):
        raise ToolError("invalid_argument", "control_id looks like F-20261125-refunds")
    return control_id


class Control(ControlRepository):
    """The run's team's control repository, reached with the user's own connection."""

    def __init__(self, platform: "Platform", caller: "Caller", write: bool = True):
        from user_agent_mcp.systems import _credential, _edition, _run_team, scope

        self.team = _run_team(caller)
        settings = (scope(caller).get(self.team) or {}).get("control_repo")
        if not settings:
            raise ToolError("constraint_denied", "your team has no control repository in this environment")
        system, edition = _edition(caller, settings["provider"])
        base_url = settings.get("base_url") or caller.bundle.config["providers"][settings["provider"]].get("base_url")
        self.settings = settings
        client = repository(
            system, edition, base_url, settings["repo"], _credential(platform, caller, settings["provider"])
        )
        super().__init__(
            client,
            settings.get("branch", "main"),
            settings.get("system_accounts") or (),
            caller.identity.email,
        )

    def require_approved(self, control_id: str, kind: str) -> dict[str, Any]:
        found = self.approval(control_id, kind)
        if not found["approved"]:
            how = "approve it in chat first"
            if kind == "feature":
                how = "approve the feature in chat first (feature_open)"
            raise ToolError("not_approved", f"{kind}.md of {control_id} is not approved: {how}")
        return found


async def _rule[T](fn) -> T:
    """A control repository step in a thread: its rule's refusals and downstream errors as tool errors."""
    import asyncio

    try:
        return await asyncio.to_thread(fn)
    except ConnectorError as exc:
        raise ToolError(f"downstream_{exc.code}", exc.message) from exc
    except ControlError as exc:
        raise ToolError(exc.code, exc.message) from exc


def _open_pull_requests(control: Control) -> list[dict[str, Any]]:
    return control.open_pull_requests()


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return slug or "feature"


def _body(content: Any) -> str:
    if not isinstance(content, str) or not content.strip() or len(content) > MAX_ARTIFACT:
        raise ToolError("invalid_argument", "each artifact needs its Markdown text (at most 200,000 characters)")
    return FRONT_MATTER.sub("", content.lstrip(), count=1)


async def feature_open(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """The feature the user approved in chat (DEC-0018): its branch `agentic-sdlc/feature/<control-id>` on the control
    repository, with feature.md and the approval (who, when) committed to it as the user. A feature already open under
    the same control ID or name is returned instead; nothing is opened twice."""
    from user_agent_mcp.systems import _call

    control = Control(platform, caller)
    if args.get("control_id"):
        control_id = _check_id(args["control_id"])
        if not await _call(lambda: control.has_branch(control_id)):
            old = await _call(lambda: control.client.branches(f"feature/{control_id}"))
            if f"feature/{control_id}" in old:
                raise ToolError(
                    "not_found",
                    f"{control_id} was opened before DEC-0018 (feature/{control_id}) and is not continued: open the "
                    "feature again without its control ID",
                )
            raise ToolError("not_found", f"{control_id} has no feature branch")
        return {"control_id": control_id, "branch": feature_branch(control_id), "already_open": True}
    body = _body(args.get("content"))
    summary = str(args.get("summary") or body.splitlines()[0])
    slug = _slug(summary)
    named = re.compile(rf"^{re.escape(BRANCH_PREFIX)}(F-[0-9]{{8}}-{re.escape(slug)}(-[0-9]+)?)$")
    for branch in await _call(lambda: control.client.branches(f"{BRANCH_PREFIX}F-")):
        match = named.match(branch)
        if match:
            return {"control_id": match.group(1), "branch": branch, "already_open": True}
    control_id = await _new_id(control, summary)
    branch = feature_branch(control_id)
    meta = {
        "control_id": control_id,
        "team": control.team,
        "kind": "feature",
        "summary": " ".join(summary.split())[:150],
        "drafted_by": control.by,
        "approved_by": control.by,
        "approved_at": _now(),
        "approved_in": "chat",
        **({"epic": args["epic"]} if isinstance(args.get("epic"), str) and args["epic"] else {}),
    }
    await _call(lambda: control.client.create_branch(branch, control.branch))
    await _call(
        lambda: control.client.commit_file(
            path_of(control_id, "feature"),
            _with_front_matter(body, meta),
            branch,
            f"{control_id}: feature approved by {control.by} in chat",
        )
    )
    return {"control_id": control_id, "branch": branch, "files": [path_of(control_id, "feature")]}


async def feature_targets(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Records the approved feature's target repositories (the team's default when none is named) on its branch.
    No branch is opened on them: ci_workflow_agent creates `agentic-sdlc/feature/<control-id>` there when it
    implements the merged feature (DEC-0018)."""
    from user_agent_mcp.systems import _call, _repo

    control = Control(platform, caller)
    control_id = _check_id(args.get("control_id"))
    await _call(lambda: control.require_approved(control_id, "feature"))
    names = [r for r in args.get("repositories") or [] if isinstance(r, str)][:10] or [None]
    repos: list[str] = []
    for name in names:
        _, repo = _repo(platform, caller, name, write=True)
        if repo["repo"] not in repos:
            repos.append(repo["repo"])
    entry = {"action": "targets", "system": "repositories", "results": {"repositories": repos}}
    await _call(lambda: control.record(control_id, entry))
    return {"control_id": control_id, "branch": feature_branch(control_id), "repositories": repos}


async def control_publish(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Commits the design the user approved in chat to the feature's branch, as the user, with the approval in its
    front matter (DEC-0018). The feature's pull request into main comes later, with the plans (feature_finalize)."""
    control = Control(platform, caller)
    kind = args.get("kind")
    if kind == "feature":
        raise ToolError("invalid_argument", "a feature is approved in chat and opened with feature_open")
    if kind != "design":
        raise ToolError("invalid_argument", "kind must be design")
    body = _body(args.get("content"))
    control_id = _check_id(args.get("control_id"))
    jira = [k for k in args.get("jira_keys") or [] if isinstance(k, str)][:50]
    asked = [t for t in args.get("knowledge_tags") or [] if isinstance(t, str)][:50]
    held = set(caller.policy.knowledge_tags)  # the team's context: `everyone` only if the team lists it (DEC-0022)
    tags = sorted({t for t in asked if t in held})
    dropped = sorted(set(asked) - set(tags))

    def publish() -> dict[str, Any]:
        feature = control.approval(control_id, "feature")
        if not feature["approved"]:
            raise ControlError("not_approved", f"feature.md of {control_id} is not approved: approve it in chat first")
        meta = {
            "team": control.team,
            "drafted_by": control.by,
            "previous": {"path": feature["path"], "commit": feature.get("commit")},
            **({"jira": jira} if jira else {}),
            "knowledge_tags": tags,  # for the event agents, when they get knowledge (DEC-0022)
        }
        return commit_approved(control, control_id, "design", body, meta)

    out = await _rule(publish)
    out["knowledge_tags"] = tags
    if dropped:
        out["knowledge_tags_dropped"] = dropped  # not the team's: tell the user
    out["next"] = "draft the implementation plan for each target repository; then finalize the feature"
    return out


async def plan_publish(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Commits the plan for one target repository, approved by the user in chat, to the feature's branch as the user
    (DEC-0018). Only for an approved design and one of the team's repositories."""
    from user_agent_mcp.systems import _repo

    control = Control(platform, caller)
    control_id = _check_id(args.get("control_id"))
    if not isinstance(args.get("repo"), str) or not args["repo"]:
        raise ToolError("invalid_argument", "name the target repository (owner/name)")
    _, repo = _repo(platform, caller, args["repo"], write=True)
    body = _body(args.get("content"))

    def publish() -> dict[str, Any]:
        design = control.approval(control_id, "design")
        if not design["approved"]:
            raise ControlError("not_approved", f"design.md of {control_id} is not approved: approve it in chat first")
        keys = jira_keys(control.links(control_id))
        meta = {
            "repo": repo["repo"],
            "team": control.team,
            "drafted_by": control.by,
            "previous": {"path": design["path"], "commit": design.get("commit")},
            **({"jira": keys} if keys else {}),
        }
        return commit_approved(control, control_id, plan_kind(repo["repo"]), body, meta)

    out = await _rule(publish)
    out["repo"] = repo["repo"]
    out["next"] = "when every target repository has its plan, finalize the feature (its pull request into main)"
    return out


def _targets_of(caller: "Caller", control: Control, links: dict[str, Any]) -> list[str]:
    from user_agent_mcp.systems import scope

    defaults = [
        r["repo"] for r in (scope(caller).get(control.team) or {}).get("repositories") or () if r.get("default")
    ]
    return _targets(links) or defaults


async def feature_finalize(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Only when the user says the plan is final: opens the feature's one pull request, `[agentic-sdlc] <summary>`,
    from its branch into main, as the user, once the feature, the design and every target repository's plan are
    approved there. An open one is returned instead. A person merging it approves the feature (DEC-0018)."""
    control = Control(platform, caller)
    control_id = _check_id(args.get("control_id"))
    description = str(args.get("description") or "")[:20_000]

    def finalize() -> dict[str, Any]:
        repos = _targets_of(caller, control, control.links(control_id))
        return open_feature(
            control,
            control_id,
            repos,
            description=description,
            footer=f"Opened by {control.by} for team {control.team}. Merging this pull request approves the feature, "
            "its design and its plans; then the implementation can be requested (DEC-0018).",
        )

    out = await _rule(finalize)
    out["next"] = "a person reviews and merges the pull request into main; then request the implementation"
    return out


async def _new_id(control: Control, summary: str) -> str:
    from user_agent_mcp.systems import _call

    base = f"F-{datetime.now(UTC):%Y%m%d}-{_slug(summary)}"
    for n in range(1, 20):
        candidate = base if n == 1 else f"{base[:46]}-{n}"
        taken = await _call(
            lambda c=candidate: (
                control.has_branch(c) or control.client.last_change(path_of(c, "feature"), control.branch) is not None
            )
        )
        if not taken:
            return candidate
    raise ToolError("conflict", "too many features with this name today; give a different summary")


async def control_status(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """Whether a feature's artifacts are approved (in chat on its branch, or merged into main), the state of the
    feature's pull request, what has been written from them, and, on request, their text. Finds the feature by
    control ID or by the Jira key of its feature issue."""
    from user_agent_mcp.systems import _call

    control = Control(platform, caller)
    control_id = args.get("control_id")
    jira_key = args.get("jira_key")
    if not control_id and isinstance(jira_key, str):
        control_id = await _control_id_of(platform, caller, jira_key)
    control_id = _check_id(control_id)
    artifacts = {}
    for kind in KINDS:
        found = await _call(lambda k=kind: control.approval(control_id, k))
        if args.get("include_content") and found["published"]:
            text = await _call(lambda p=found["path"], b=found["branch"]: control.read(p, b))
            found["content"] = FRONT_MATTER.sub("", (text or "").lstrip(), count=1)[:MAX_ARTIFACT]
        artifacts[kind] = found
    links = await _call(lambda: control.links(control_id))
    design = artifacts.get("design") or {}
    design_text = (
        await _call(lambda: control.read(design["path"], design["branch"])) if design.get("published") else None
    )
    knowledge_tags = front_matter(design_text or "").get("knowledge_tags") or []
    targets = _targets_of(caller, control, links)
    plans = {}
    for repo in targets:  # each target repository's plan
        found = await _call(lambda r=repo: control.approval(control_id, plan_kind(r)))
        if args.get("include_content") and found["published"]:
            text = await _call(lambda p=found["path"], b=found["branch"]: control.read(p, b))
            found["content"] = FRONT_MATTER.sub("", (text or "").lstrip(), count=1)[:MAX_ARTIFACT]
        plans[repo] = found
    result = {
        "control_id": control_id,
        "team": control.team,
        "repository": control.settings["repo"],
        "branch": control.home(control_id),
        "artifacts": artifacts,
        "plans": plans,
        "target_repositories": targets,
        "jira_keys": jira_keys(links),
        "knowledge_tags": [t for t in knowledge_tags if isinstance(t, str)],  # the design's (DEC-0022)
        "writes": links.get("writes") or [],
        "feature_pull_request": await _call(lambda: _feature_pull_request(control, control_id, artifacts)),
    }
    if isinstance(jira_key, str):
        result["jira_feature_recorded"] = any(
            (w.get("results") or {}).get("feature") == jira_key for w in result["writes"]
        )
    return result


def _feature_pull_request(control: Control, control_id: str, artifacts: dict[str, Any]) -> dict[str, Any]:
    """The feature's pull request into main: merged (with who merged), open, or not opened yet."""
    feature = artifacts.get("feature") or {}
    if feature.get("merged"):
        return {
            "state": "merged",
            "number": feature.get("pull_request"),
            "merged_by": feature.get("merged_by"),
            "url": feature.get("url"),
        }
    for pr in control.open_pull_requests():
        if pr.get("control_id") == control_id:
            return {"state": "open", "number": pr["number"], "url": pr["url"], "title": pr["title"]}
    return {"state": "not_opened"}


SDLC_LINK = re.compile(r"^sdlc-control (F-[0-9]{8}-[a-z0-9-]{1,40})$")


async def _control_id_of(platform: "Platform", caller: "Caller", key: str) -> str:
    """The control ID a Jira feature was created from: the link jira_create_feature put on it, checked against
    links.yaml by the caller (`jira_feature_recorded`)."""
    from user_agent_mcp.systems import _call, _jira, _jira_projects, _project_of

    allowed = _jira_projects(caller, write=True)
    project = _project_of(key, allowed)
    jira = _jira(platform, caller, allowed[project][1])
    for link in await _call(lambda: jira.remote_links(key)):
        match = SDLC_LINK.match(link.get("title") or "")
        if match:
            return match.group(1)
    raise ToolError("not_found", f"{key} was not created from the control repository (no sdlc-control link)")


async def control_pull_requests(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    """The open pull requests on the run's team's control repository, with the feature and artifact each is for."""
    from user_agent_mcp.systems import _call

    control = Control(platform, caller)
    return {"repository": control.settings["repo"], "pull_requests": await _call(lambda: _open_pull_requests(control))}
