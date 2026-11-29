"""A team's sdlc-control repository (DEC-0012, DEC-0018; FR-SDLC-001, FR-SDLC-013), shared by user_agent_mcp (as the
user) and event_agent_mcp (as the system identity).

A feature lives on one branch, `agentic-sdlc/feature/<control-id>`: `features/<control-id>/feature.md`, `design.md`
and one `plan-<repo>.md` per target repository, each committed there as the user after the user approved it in chat
(the approval in its front matter), and `links.yaml`, the record of every write made from them. When the plan is
final, one pull request titled `[agentic-sdlc] <feature summary>` takes the branch into main; a person merging it
approves the feature, and only a merged feature is implemented. Writes after the merge are recorded on the same
branch, created again from main if it was deleted. No write ever goes to main.

Which repository is the team's, and with whose connection it is reached, is the caller's business; this module only
knows the layout and the rules. A merge by one of the repository's system accounts (machine users) never approves.
"""

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import yaml
from sdlc_connectors import Change, ConnectorError

CONTROL_ID = re.compile(r"^F-[0-9]{8}-[a-z0-9][a-z0-9-]{0,39}$")
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
TAG = "[agentic-sdlc]"
BRANCH_PREFIX = "agentic-sdlc/feature/"
# The one branch an agent creates for a feature, on the control repository and on each target repository.
BRANCH = re.compile(r"^agentic-sdlc/feature/(?P<control_id>F-[0-9]{8}-[a-z0-9][a-z0-9-]{0,39})$")
KINDS = ("feature", "design")
MAX_ARTIFACT = 200_000
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?", re.S)


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def plan_kind(repo: str) -> str:
    """The artifact kind of the plan for one target repository: `plan-<name>` (the part after the owner)."""
    name = repo.rsplit("/", 1)[-1]
    if not REPO_NAME.match(name):
        raise ValueError(f"not a repository name: {repo!r}")
    return f"plan-{name}"


def path_of(control_id: str, kind: str) -> str:
    return f"features/{control_id}/{kind}.md"


def links_path(control_id: str) -> str:
    return f"features/{control_id}/links.yaml"


def feature_branch(control_id: str) -> str:
    return f"{BRANCH_PREFIX}{control_id}"


def tagged(summary: str) -> str:
    """A pull request title: `[agentic-sdlc] <feature name or summary>`."""
    text = " ".join(str(summary or "").split())
    if text.lower().startswith(TAG):
        text = text[len(TAG) :].strip()
    return f"{TAG} {text or 'feature'}"[:200]


def front_matter(text: str) -> dict[str, Any]:
    match = FRONT_MATTER.match(text.lstrip())
    try:
        meta = yaml.safe_load(match.group(1)) if match else None
    except yaml.YAMLError:
        meta = None
    return meta if isinstance(meta, dict) else {}


def without_front_matter(text: str) -> str:
    return FRONT_MATTER.sub("", text.lstrip(), count=1).lstrip("\n")


def with_front_matter(body: str, meta: dict[str, Any]) -> str:
    return "---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True) + "---\n\n" + body.strip() + "\n"


def branch_parts(branch: str) -> dict[str, str]:
    """The control ID a pull request's source branch names, or nothing."""
    match = BRANCH.match(branch)
    return {"control_id": match["control_id"]} if match else {}


class ControlRepository:
    """One team's control repository through a repository connector (`sdlc_connectors.repository`)."""

    def __init__(self, client: Any, branch: str = "main", system_accounts: Iterable[str] = (), by: str = ""):
        self.client, self.branch, self.by = client, branch, by
        self.system_accounts = {a.lower() for a in system_accounts}

    def has_branch(self, control_id: str) -> bool:
        branch = feature_branch(control_id)
        return branch in self.client.branches(branch)

    def home(self, control_id: str) -> str:
        """Where a feature's files are read: its branch while it exists, else main (after a merge and a deletion)."""
        return feature_branch(control_id) if self.has_branch(control_id) else self.branch

    def writable(self, control_id: str) -> str:
        """The feature's branch, created again from main if it was deleted after the merge: the only branch any
        write of this feature goes to."""
        branch = feature_branch(control_id)
        self.client.create_branch(branch, self.branch)
        return branch

    def _by_person(self, change: Change) -> bool:
        return bool(change.merged_by) and change.merged_by.lower() not in self.system_accounts

    def approval(self, control_id: str, kind: str) -> dict[str, Any]:
        """Whether an artifact is approved, and how.

        `merged`: on main, last changed by a pull request a person merged (the feature's pull request, or an earlier
        rule's). `approved`: merged, or approved by the user in chat on the feature's branch (`approved_by` in its
        front matter, written by the server). Only `merged` lets an implementation start."""
        path = path_of(control_id, kind)
        found: dict[str, Any] = {"path": path, "published": False, "approved": False, "merged": False}
        on_main: Change | None = self.client.last_change(path, self.branch)
        if on_main is not None and on_main.pull_request and self._by_person(on_main):
            found |= {"branch": self.branch, "published": True, "commit": on_main.commit, "approved": True}
            found |= {"merged": True, "approved_in": "merge", "pull_request": on_main.pull_request}
            found |= {"merged_by": on_main.merged_by, "url": on_main.url}
            return found
        main_reason = None
        if on_main is not None:
            main_reason = (
                f"merged by a system account ({on_main.merged_by}), not a person"
                if on_main.pull_request
                else f"the last change on {self.branch} did not come from a merged pull request"
            )
        branch = feature_branch(control_id)
        change = self.client.last_change(path, branch) if self.has_branch(control_id) else None
        if change is None:
            found["branch"] = self.branch if on_main is not None else branch
            if on_main is not None:
                found |= {"published": True, "commit": on_main.commit, "reason": main_reason}
            return found
        meta = front_matter(self.read(path, branch) or "")
        found |= {"branch": branch, "published": True, "commit": change.commit}
        if meta.get("approved_by"):
            found |= {"approved": True, "approved_in": "chat"}
            found |= {"approved_by": meta.get("approved_by"), "approved_at": meta.get("approved_at")}
            found["reason"] = main_reason or "approved in chat; the feature's pull request into main is not merged yet"
        else:
            found["reason"] = f"{kind}.md has no recorded approval"
        return found

    def read(self, path: str, branch: str | None = None) -> str | None:
        try:
            return self.client.read_file(path, branch or self.branch)
        except ConnectorError as exc:
            if exc.code == "not_found":
                return None
            raise

    def links(self, control_id: str) -> dict[str, Any]:
        text = self.read(links_path(control_id), self.home(control_id))
        doc = yaml.safe_load(text) if text else None
        return doc if isinstance(doc, dict) else {"writes": []}

    def record(self, control_id: str, entry: dict[str, Any]) -> None:
        """Adds one write and its results to the feature's links.yaml, committed on the feature's branch."""
        doc = self.links(control_id)
        doc.setdefault("writes", []).append({"at": now(), "by": self.by, **entry})
        text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        branch = self.writable(control_id)
        self.client.commit_file(links_path(control_id), text, branch, f"{control_id}: record {entry['action']}")

    def summary(self, control_id: str) -> str:
        """The feature's name for pull request titles: `summary` in feature.md's front matter, else its first
        heading, else the control ID."""
        text = self.read(path_of(control_id, "feature"), self.home(control_id)) or ""
        meta = front_matter(text)
        if isinstance(meta.get("summary"), str) and meta["summary"].strip():
            return meta["summary"].strip()
        for line in without_front_matter(text).splitlines():
            if line.startswith("#"):
                return line.lstrip("#").strip() or control_id
        return control_id

    def open_pull_requests(self) -> list[dict[str, Any]]:
        """The open pull requests, with the control ID their branch names."""
        return [
            {
                "number": pr.number,
                "title": pr.title,
                "url": pr.url,
                "branch": pr.branch,
                "author": pr.author,
                **branch_parts(pr.branch),
            }
            for pr in self.client.open_pull_requests()
        ]


# The rules both servers follow (DEC-0018: the user's artifacts in chat, the system identity's implementation) -------

PATH = re.compile(r"^[A-Za-z0-9_.@+-]+(/[A-Za-z0-9_.@+-]+)*$")
MAX_CHANGES, MAX_FILE, MAX_TOTAL = 200, 500_000, 5_000_000


class ControlError(Exception):
    """A rule of the control repository refused the step; each server reports it as its own tool error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def jira_keys(links: dict[str, Any]) -> list[str]:
    """The Jira keys the feature's writes created (its feature and stories), in order."""
    keys: list[str] = []
    for write in links.get("writes") or ():
        results = write.get("results") or {}
        for key in [results.get("feature"), *(results.get("stories") or ())]:
            if isinstance(key, str) and key not in keys:
                keys.append(key)
    return keys


def targets(links: dict[str, Any]) -> list[str]:
    """The feature's target repositories: recorded when the feature was approved (`targets`), or the repositories
    its branch was opened on under an earlier rule (`open_branches`)."""
    found: list[str] = []
    for write in links.get("writes") or ():
        results = write.get("results") or {}
        if write.get("action") == "targets":
            names = results.get("repositories") or ()
        elif write.get("action") == "open_branches":
            names = [r for r in results if r != "branch"]
        else:
            continue
        found += [r for r in names if isinstance(r, str) and r not in found]
    return found


def implementation_branch(control_id: str) -> str:
    """The branch of a feature's changes on a target repository: the same `agentic-sdlc/feature/<control-id>`."""
    return feature_branch(control_id)


def check_changes(value: Any) -> list[dict[str, Any]]:
    """Whole-file changes, [{path, content} | {path, delete: true}], inside the repository and within the limits."""
    if not isinstance(value, list) or not value or len(value) > MAX_CHANGES:
        raise ControlError("invalid_argument", f"changes is a list of 1 to {MAX_CHANGES} file changes")
    out, total = [], 0
    for change in value:
        path = change.get("path") if isinstance(change, dict) else None
        if not isinstance(path, str) or not PATH.match(path) or ".." in path.split("/") or path.startswith(".git/"):
            raise ControlError("invalid_argument", "each change names a relative path inside the repository")
        if change.get("delete") is True:
            out.append({"path": path, "delete": True})
            continue
        content = change.get("content")
        if not isinstance(content, str) or len(content) > MAX_FILE:
            raise ControlError("invalid_argument", f"{path}: content is the whole file (at most {MAX_FILE} characters)")
        total += len(content)
        out.append({"path": path, "content": content})
    if total > MAX_TOTAL:
        raise ControlError("invalid_argument", "the changes are too large for one run")
    return out


def require_feature_branch(control: ControlRepository, control_id: str) -> str:
    if not control.has_branch(control_id):
        old = f"feature/{control_id}"
        if old in control.client.branches(old):
            raise ControlError(
                "not_found",
                f"{control_id} was opened before DEC-0018 (on {old}) and is not continued: approve the feature again "
                "in chat, without its control ID, to open it on a new agentic-sdlc/feature/ branch",
            )
        raise ControlError(
            "not_found", f"{control_id} has no branch {feature_branch(control_id)}: approve the feature in chat first"
        )
    return feature_branch(control_id)


def require_approved(control: ControlRepository, control_id: str, kind: str) -> dict[str, Any]:
    """Approved in chat on the feature's branch, or merged into main."""
    found = control.approval(control_id, kind)
    if not found["approved"]:
        reason = found.get("reason") or "not published"
        raise ControlError("not_approved", f"{kind}.md of {control_id} is not approved: {reason}")
    return found


def require_merged(control: ControlRepository, control_id: str, kind: str) -> dict[str, Any]:
    """On main through a pull request a person merged: what an implementation needs."""
    found = control.approval(control_id, kind)
    if not found["merged"]:
        reason = found.get("reason") or "not published"
        raise ControlError(
            "not_approved", f"{kind}.md of {control_id} is not merged into {control.branch} by a person: {reason}"
        )
    return found


def commit_approved(
    control: ControlRepository,
    control_id: str,
    kind: str,
    content: Any,
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Commits an artifact the user approved in chat to the feature's branch, with the approval in its front matter
    (written here, never by the model). An artifact already merged into main is never changed: a change after the
    merge starts a new feature."""
    if not isinstance(content, str) or not content.strip() or len(content) > MAX_ARTIFACT:
        raise ControlError("invalid_argument", "content is the artifact's Markdown (at most 200,000 characters)")
    branch = require_feature_branch(control, control_id)
    if control.approval(control_id, kind)["merged"]:
        raise ControlError("already_done", f"{kind}.md of {control_id} is merged; a change now starts a new feature")
    full = {
        "control_id": control_id,
        "kind": kind,
        **meta,
        "approved_by": control.by,
        "approved_at": now(),
        "approved_in": "chat",
    }
    path = path_of(control_id, kind)
    commit = control.client.commit_file(
        path,
        with_front_matter(without_front_matter(content), full),
        branch,
        f"{control_id}: {kind} approved by {control.by} in chat",
    )
    return {"control_id": control_id, "kind": kind, "branch": branch, "path": path, "commit": commit}


def _description(description: str, control_id: str, keys: list[str], *more: str) -> str:
    lines = [description[:20_000].strip(), "", "---", f"Control ID: {control_id}"]
    if keys:
        lines.append(f"Jira: {' '.join(keys)}")
    lines += [m for m in more if m]
    return "\n".join(lines).strip()


def open_feature(
    control: ControlRepository,
    control_id: str,
    repos: list[str],
    *,
    description: str,
    footer: str,
) -> dict[str, Any]:
    """The feature's one pull request from its branch into main, titled `[agentic-sdlc] <summary>`: only when the
    feature, its design and a plan for every target repository are approved on the branch. An open one is returned
    instead of a second."""
    branch = require_feature_branch(control, control_id)
    if not repos:
        raise ControlError("not_approved", f"{control_id} names no target repository")
    kinds = ["feature", "design", *(plan_kind(r) for r in repos)]
    missing = [k for k in kinds if not control.approval(control_id, k)["approved"]]
    if missing:
        raise ControlError("not_approved", f"not approved on {branch} yet: {', '.join(m + '.md' for m in missing)}")
    for pr in control.open_pull_requests():
        if pr.get("control_id") == control_id:
            found = {"number": pr["number"], "url": pr["url"], "branch": pr["branch"], "base": control.branch}
            return {"control_id": control_id, "already_open": True, "pull_request": found}
    keys = jira_keys(control.links(control_id))
    title = tagged(control.summary(control_id))
    body = _description(description, control_id, keys, f"Target repositories: {', '.join(repos)}", footer)
    pr = control.client.create_pull_request(branch, control.branch, title, body)
    results = {"pull_request": pr.number, "url": pr.url, "branch": branch, "base": control.branch}
    control.record(control_id, {"action": "feature_pull_request", "system": "control", "results": results})
    return {"control_id": control_id, "title": title, "pull_request": results}


def open_implementation(
    control: ControlRepository,
    client: Any,
    repo: dict[str, Any],
    control_id: str,
    *,
    description: str,
    footer: str,
    record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The implementation pull request from `agentic-sdlc/feature/<control-id>` (already pushed) into the target
    repository's default branch, titled `[agentic-sdlc] <summary>`: only for a plan a person merged into main, and an
    open one is returned instead of a second."""
    kind = plan_kind(repo["repo"])
    branch, base = implementation_branch(control_id), repo.get("default_branch", "main")
    plan = require_merged(control, control_id, kind)
    feature = control.approval(control_id, "feature")
    if branch not in client.branches(branch):
        raise ControlError("not_found", f"{branch} is not on {repo['repo']}: build and push the change first")
    for pr in client.open_pull_requests():
        if pr.branch == branch:
            found = {"number": pr.number, "url": pr.url, "branch": pr.branch}
            return {"control_id": control_id, "repo": repo["repo"], "already_open": True, "pull_request": found}
    keys = jira_keys(control.links(control_id))
    origin = f"From {plan.get('url') or plan['path']} (the feature merged by {feature.get('merged_by') or 'a person'})."
    body = _description(description, control_id, keys, origin, footer)
    title = tagged(control.summary(control_id))
    pr = client.create_pull_request(branch, base, title, body)
    results = {"repo": repo["repo"], "pull_request": pr.number, "url": pr.url, "branch": branch, "base": base}
    entry = {"action": "implementation_pull_request", "system": "repositories", **(record or {}), "results": results}
    control.record(control_id, entry)
    return {"control_id": control_id, "repo": repo["repo"], "pull_request": results, "jira_keys": keys}
