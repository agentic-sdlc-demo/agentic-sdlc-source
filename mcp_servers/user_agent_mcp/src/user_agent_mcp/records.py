"""Confirming an incident or bug record in chat (DEC-0030, FR-SDLC-010).

operations_agent keeps each record as a team artifact. A member of the team confirms one in chat: `record_publish`
commits it, as the user with their own connection, to `incidents/<fp>.md` or `bugs/<fp>.md` on a branch
`agentic-sdlc/<kind>/<fp>` of the team's control repository and opens its one pull request into main. A person merging
it approves the record (DEC-0012); the merge's webhook, or a `confirm` request from chat, then starts
operations_agent's `incident_confirm`, which writes the one Jira issue. `record_status` says where a record is.

The checks are this server's: the record is the run's team's, the user is in that team, and a record already merged
or already in Jira is not published again.
"""

from typing import TYPE_CHECKING, Any

from sdlc_control import front_matter, without_front_matter
from sdlc_control.records import (
    FINGERPRINT,
    RECORD_KINDS,
    publish_record,
    record_approval,
    record_pull_request,
)

from user_agent_mcp.control import Control, _rule
from user_agent_mcp.errors import ToolError

if TYPE_CHECKING:
    from user_agent_mcp.platform import Caller, Platform

FACTS = ("title", "source", "target_kind", "target", "project", "region", "first_seen", "last_seen", "occurrence_count")


def _fingerprint(args: dict[str, Any]) -> str:
    fp = args.get("fingerprint")
    if not isinstance(fp, str) or not FINGERPRINT.match(fp):
        raise ToolError("invalid_argument", "fingerprint is the record's, such as alert-sdlc-ui-1a2b3c4d")
    return fp


def _record(platform: "Platform", caller: "Caller", team: str, fp: str) -> dict[str, Any] | None:
    """The team artifact of the record (audited as a team read), or None once it has expired."""
    from user_agent_mcp.tools import _read_team_artifact

    try:
        found = _read_team_artifact(platform, caller, team, fp, None)
    except ToolError as exc:
        if exc.code == "not_found":
            return None
        raise
    meta = front_matter(found["content"])
    return {"meta": meta, "content": without_front_matter(found["content"]), "version": found["version"]}


async def record_status(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    fp = _fingerprint(args)
    control = Control(platform, caller, write=False)
    record = _record(platform, caller, control.team, fp)
    approval = await _rule(lambda: record_approval(control, fp))
    open_pr = None if approval["approved"] else await _rule(lambda: record_pull_request(control, fp))
    meta = (record or {}).get("meta") or {}
    state = "merged" if approval["approved"] else "open" if open_pr else "not_published"
    return {
        "fingerprint": fp,
        "team": control.team,
        "repository": control.settings["repo"],
        "record": {k: meta.get(k) for k in ("kind", "state", "jira", "title")} if record else None,
        "pull_request": (
            {
                "state": "merged",
                "number": approval["pull_request"],
                "url": approval.get("url"),
                "kind": approval["kind"],
                "merged_by": approval.get("merged_by"),
            }
            if approval["approved"]
            else {"state": "open", **open_pr}
            if open_pr
            else {"state": "not_published", "reason": approval.get("reason")}
        ),
        "state": state,
    }


async def record_publish(platform: "Platform", caller: "Caller", args: dict[str, Any]) -> dict[str, Any]:
    fp = _fingerprint(args)
    control = Control(platform, caller)
    record = _record(platform, caller, control.team, fp)
    if record is None:
        raise ToolError("not_found", f"team {control.team} has no record {fp} (records are kept 30 days)")
    meta = record["meta"]
    if meta.get("state") == "confirmed" and meta.get("jira"):
        raise ToolError("already_done", f"{fp} is already confirmed: its Jira issue is {meta['jira']}")
    kind = args.get("kind") or meta.get("kind")
    if kind not in RECORD_KINDS:
        raise ToolError("invalid_argument", "kind is incident or bug")
    content = args.get("content") or record["content"]
    if not isinstance(content, str):
        raise ToolError("invalid_argument", "content is the record's Markdown")
    title = str(args.get("title") or meta.get("title") or fp)[:150]
    facts = {k: meta[k] for k in FACTS if meta.get(k) not in (None, "")} | {"title": title}
    facts |= {"team": control.team, "record_version": record["version"]}
    jira = next((j for j in (control_jira(caller, control.team)) if j.get("default")), None)
    where = f"one Jira {kind} issue in {jira['project']}" if jira else "its Jira issue"
    description = "\n".join(
        [
            f"{kind.capitalize()} record `{fp}` of team {control.team}, confirmed in chat by {control.by}.",
            "",
            f"Merging this pull request approves {where}; operations_agent writes it after the merge and comments "
            "its key here. Closing it without merging writes nothing.",
            "",
            "---",
            f"Fingerprint: {fp}",
        ]
    )

    def publish() -> dict[str, Any]:
        return publish_record(control, kind, fp, content, facts, title=title, description=description)

    out = await _rule(publish)
    out |= {"team": control.team, "repository": control.settings["repo"], "kind": kind}
    out["next"] = (
        "Someone on the team reviews and merges the pull request; then its Jira issue follows (or ask for it with "
        "request_record_issue once merged)."
    )
    return out


def control_jira(caller: "Caller", team: str) -> list[dict[str, Any]]:
    from user_agent_mcp.systems import scope

    return list((scope(caller).get(team) or {}).get("jira") or ())
