"""Incident and bug records on a team's control repository (DEC-0030), shared by user_agent_mcp (publishing a record
as the user who confirmed it) and event_agent_mcp (reading whether it is approved before the Jira issue).

A record is a team artifact first, written by operations_agent. A member of the team confirms it in chat; it is then
committed as `incidents/<fingerprint>.md` or `bugs/<fingerprint>.md` on a branch `agentic-sdlc/<kind>/<fingerprint>`,
and one pull request takes it into main. A person merging that pull request approves it (DEC-0012): only then is its
one Jira issue written. A record already on main is never changed; its issue carries the later updates.
"""

import re
from typing import Any

from sdlc_control import (
    TAG,
    ControlError,
    ControlRepository,
    front_matter,
    now,
    with_front_matter,
    without_front_matter,
)

RECORD_KINDS = ("incident", "bug")
FINGERPRINT = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
RECORD_BRANCH = re.compile(r"^agentic-sdlc/(?P<kind>incident|bug)/(?P<fingerprint>[a-z0-9][a-z0-9-]{0,79})$")
MAX_RECORD = 100_000


def check_kind(kind: Any) -> str:
    if kind not in RECORD_KINDS:
        raise ControlError("invalid_argument", "kind is incident or bug")
    return kind


def check_fingerprint(fingerprint: Any) -> str:
    if not isinstance(fingerprint, str) or not FINGERPRINT.match(fingerprint):
        raise ControlError("invalid_argument", "a fingerprint is lowercase letters, digits and '-' (at most 80)")
    return fingerprint


def record_branch(kind: str, fingerprint: str) -> str:
    return f"agentic-sdlc/{check_kind(kind)}/{check_fingerprint(fingerprint)}"


def record_path(kind: str, fingerprint: str) -> str:
    return f"{check_kind(kind)}s/{check_fingerprint(fingerprint)}.md"


def record_title(kind: str, title: str) -> str:
    """The pull request's title, and the Jira issue's summary: `[agentic-sdlc] Incident: <title>`."""
    text = " ".join(str(title or "").split())[:150] or "record"
    return f"{TAG} {kind.capitalize()}: {text}"


def record_approval(control: ControlRepository, fingerprint: str) -> dict[str, Any]:
    """Whether the record of a fingerprint is on main from a pull request a person merged, under either kind (the
    user may change the kind when confirming). `approved` is the only state that lets its Jira issue be written."""
    check_fingerprint(fingerprint)
    reasons = []
    for kind in RECORD_KINDS:
        path = record_path(kind, fingerprint)
        change = control.client.last_change(path, control.branch)
        if change is None:
            continue
        found = {"kind": kind, "path": path, "commit": change.commit, "published": True}
        if change.pull_request and control._by_person(change):
            return found | {
                "approved": True,
                "pull_request": change.pull_request,
                "merged_by": change.merged_by,
                "url": change.url,
            }
        reasons.append(
            f"{path} was merged by a system account ({change.merged_by}), not a person"
            if change.pull_request
            else f"the last change to {path} on {control.branch} did not come from a merged pull request"
        )
    return {
        "approved": False,
        "published": bool(reasons),
        "reason": "; ".join(reasons) or f"no record of {fingerprint} on {control.branch}: confirm it in chat first",
    }


def record_pull_request(control: ControlRepository, fingerprint: str) -> dict[str, Any] | None:
    """The open pull request of a fingerprint's record, under either kind, or None."""
    branches = {record_branch(k, fingerprint): k for k in RECORD_KINDS}
    for pr in control.client.open_pull_requests():
        if pr.branch in branches:
            return {"number": pr.number, "url": pr.url, "branch": pr.branch, "kind": branches[pr.branch]}
    return None


def publish_record(
    control: ControlRepository,
    kind: str,
    fingerprint: str,
    content: str,
    meta: dict[str, Any],
    *,
    title: str,
    description: str,
) -> dict[str, Any]:
    """Commits the record, as the connection's owner, on `agentic-sdlc/<kind>/<fingerprint>` (created from main) and
    opens its one pull request into main. An open pull request of the same fingerprint is returned instead of a second;
    a record already approved on main is never changed."""
    check_kind(kind)
    if not isinstance(content, str) or not content.strip() or len(content) > MAX_RECORD:
        raise ControlError("invalid_argument", f"content is the record's Markdown (at most {MAX_RECORD:,} characters)")
    approved = record_approval(control, fingerprint)
    if approved["approved"]:
        raise ControlError(
            "already_done",
            f"{approved['path']} is already merged (pull request {approved['pull_request']}): its Jira issue follows "
            "from that merge",
        )
    open_pr = record_pull_request(control, fingerprint)
    if open_pr:
        return {"fingerprint": fingerprint, "already_open": True, "pull_request": open_pr}
    branch, path = record_branch(kind, fingerprint), record_path(kind, fingerprint)
    full = {
        "fingerprint": fingerprint,
        "kind": kind,
        **meta,
        "confirmed_by": control.by,
        "confirmed_at": now(),
        "confirmed_in": "chat",
    }
    control.client.create_branch(branch, control.branch)
    commit = control.client.commit_file(
        path,
        with_front_matter(without_front_matter(content), full),
        branch,
        f"{kind} {fingerprint}: confirmed by {control.by} in chat",
    )
    pr = control.client.create_pull_request(branch, control.branch, record_title(kind, title), description[:20_000])
    found = {"number": pr.number, "url": pr.url, "branch": branch, "kind": kind}
    return {"fingerprint": fingerprint, "path": path, "commit": commit, "pull_request": found}


def read_record(control: ControlRepository, fingerprint: str) -> dict[str, Any]:
    """The approved record: its front matter, its Markdown without it, and how it was approved. Raises not_approved."""
    found = record_approval(control, fingerprint)
    if not found["approved"]:
        raise ControlError("not_approved", f"the record of {fingerprint} is not approved: {found['reason']}")
    text = control.read(found["path"], control.branch) or ""
    return found | {"meta": front_matter(text), "content": without_front_matter(text)}
