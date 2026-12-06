"""Operations writes for operations_agent (DEC-0030, FR-SDLC-008, FR-SDLC-010): `ops_write`.

- `incident_record`: the record of one fingerprint as a team artifact of the run's team (`artifacts/teams/<team>/
  <fingerprint>/`), created or updated with the diagnosis, evidence and occurrences. A record is `open` until its Jira
  issue exists, then `confirmed` with the issue's key.
- `incident_jira`: the record's one Jira issue, only once a team member confirmed the record in chat and a person
  merged its pull request on the team's control repository (`incidents/<fp>.md` or `bugs/<fp>.md` on main); its key
  goes on that pull request and on the record. Later, a comment on that issue (a new occurrence, a post-incident
  summary). Anything else is `not_approved`. The issue is found by its label `sdlc-fp-<fingerprint>` first, so a second
  run never creates a second issue.
- `commit_comment`: a deployment's outcome on the commit a revision's image is tagged with, in the service's declared
  `source_repo`, and on the merged pull request that brought it.

The fingerprint is computed here from the declared service or job, the kind of failure and, for an alert, its policy:
the agent cannot name another team's record, and the same failure always lands on the same record.
"""

import hashlib
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import sdlc_artifacts
from sdlc_control import front_matter, with_front_matter
from sdlc_control.records import RECORD_KINDS, check_fingerprint, read_record, record_title

from event_agent_mcp.errors import ToolError
from event_agent_mcp.ops import declared, revisions
from event_agent_mcp.reviews import _jira
from event_agent_mcp.tools import _call, _control, _target

if TYPE_CHECKING:
    from event_agent_mcp.platform import Platform, Run

SOURCES = {"alert": "incident", "rollout": "bug", "deployment": "bug", "job": "bug"}
TEXT_FIELDS = ("summary", "impact", "suspected_change", "reproduce", "closing_summary")
SECTIONS = (
    ("summary", "Summary"),
    ("impact", "Impact"),
    ("evidence", "Evidence"),
    ("suspected_change", "Suspected change"),
    ("reproduce", "How to reproduce"),
    ("links", "Links"),
    ("closing_summary", "Post-incident summary"),
)
MAX_TEXT, MAX_LIST, MAX_ITEM, MAX_OCCURRENCES = 10_000, 20, 2_000, 50
URL = re.compile(r"^https://[^\s]{1,490}$")
UNSAFE_LABEL = re.compile(r"[^A-Za-z0-9._:/ -]+")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint(target: dict[str, str], source: str, policy: str = "") -> str:
    """`<source>-<service or job>-<8 hex>`: the same failure of the same declared service or job (and alert policy)
    gives the same fingerprint."""
    key = "|".join((target["project"], target["kind"], target["name"], source, policy if source == "alert" else ""))
    return f"{source}-{target['name'][:50]}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def _text(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ToolError("invalid_argument", f"{key} is Markdown text of at most {MAX_TEXT:,} characters")
    return value.strip()


def _list(args: dict[str, Any], key: str, check=None) -> list[str] | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > MAX_LIST or not all(isinstance(v, str) for v in value):
        raise ToolError("invalid_argument", f"{key} is a list of at most {MAX_LIST} texts")
    items = [v.strip()[:MAX_ITEM] for v in value if v.strip()]
    if check and not all(check.match(v) for v in items):
        raise ToolError("invalid_argument", f"each of {key} is an https link")
    return items


def _label(value: str) -> str:
    return UNSAFE_LABEL.sub(" ", value).strip()[:200] or "-"


def render(meta: dict[str, Any], sections: dict[str, Any]) -> str:
    """The record's Markdown: its facts in front matter, then one section per part that has text."""
    lines = [f"# {meta['kind'].capitalize()}: {meta['title']}", ""]
    target = f"{meta['target_kind']} `{meta['target']}` in {meta['project']} ({meta['region']})"
    lines += [
        f"{meta['kind'].capitalize()} of {target}, first seen {meta['first_seen']}, last seen {meta['last_seen']}."
    ]
    if meta.get("jira"):
        lines += ["", f"Jira: {meta['jira']}"]
    for key, heading in SECTIONS:
        value = sections.get(key)
        if not value:
            continue
        lines += ["", f"## {heading}", ""]
        if isinstance(value, list):
            lines += [f"- {v}" for v in value]
        else:
            lines.append(value)
    lines += ["", "## Timeline", ""]
    lines += [
        f"- {o['at']}: {o['subject']}" + (f" ({o['note']})" if o.get("note") else "") for o in meta["occurrences"]
    ]
    return with_front_matter("\n".join(lines), {**meta, "sections": sections})


def _load(platform: "Platform", team: str, name: str) -> dict[str, Any] | None:
    try:
        found = platform.team_artifacts.read(team, name)
    except sdlc_artifacts.NotFound:
        return None
    meta = front_matter(found["content"])
    return {"meta": {k: v for k, v in meta.items() if k != "sections"}, "sections": meta.get("sections") or {}}


def _save(platform: "Platform", team: str, meta: dict[str, Any], sections: dict[str, Any]) -> dict[str, Any]:
    labels = {
        "kind": meta["kind"],
        "state": meta["state"],
        "fingerprint": meta["fingerprint"],
        "title": _label(meta["title"]),
        **({"jira": meta["jira"]} if meta.get("jira") else {}),
    }
    try:
        return platform.team_artifacts.save(team, meta["fingerprint"], render(meta, sections), labels=labels)
    except sdlc_artifacts.Invalid as exc:
        raise ToolError("invalid_argument", str(exc)) from None


# incident_record --------------------------------------------------------------------------------------------------


async def incident_record(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    target = declared(run, args)
    source = args.get("source")
    if source not in SOURCES:
        raise ToolError("invalid_argument", f"source is one of {', '.join(SOURCES)}")
    policy = str(args.get("policy") or "")[:300]
    if source == "alert" and not policy:
        raise ToolError("invalid_argument", "an alert's record needs its policy")
    fp = fingerprint(target, source, policy)
    kind = args.get("kind") or SOURCES[source]
    if kind not in RECORD_KINDS:
        raise ToolError("invalid_argument", "kind is incident or bug")
    title = args.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 150):
        raise ToolError("invalid_argument", "title is a line of at most 150 characters")
    note = str(args.get("note") or "")[:300]
    updates: dict[str, Any] = {k: v for k in TEXT_FIELDS if (v := _text(args, k)) is not None}
    for key, check in (("evidence", None), ("links", URL)):
        if (items := _list(args, key, check)) is not None:
            updates[key] = items
    subject = run.event.get("subject") or run.run_id
    now = _now()
    found = _load(platform, run.team, fp)
    created = found is None
    if created:
        if not title:
            raise ToolError("invalid_argument", "a new record needs a title")
        meta = {
            "fingerprint": fp,
            "kind": kind,
            "state": "open",
            "title": title.strip(),
            "team": run.team,
            "source": source,
            "target_kind": target["kind"],
            "target": target["name"],
            "project": target["project"],
            "region": target["region"],
            **({"policy": policy} if policy else {}),
            "first_seen": now,
            "last_seen": now,
            "occurrence_count": 0,
            "occurrences": [],
        }
        sections: dict[str, Any] = {}
    else:
        meta, sections = found["meta"], found["sections"]
        if title:
            meta["title"] = title.strip()
        if meta.get("state") == "open":
            meta["kind"] = kind  # fixed once the record is confirmed
    occurrences = [o for o in meta.get("occurrences") or [] if isinstance(o, dict)]
    previous = next((o for o in occurrences if o.get("subject") == subject), None)
    if previous:
        previous.update({"run_id": run.run_id, **({"note": note} if note else {})})
    else:
        occurrences.append({"at": now, "subject": subject, "run_id": run.run_id, **({"note": note} if note else {})})
        meta["occurrence_count"] = int(meta.get("occurrence_count") or 0) + 1
    meta["occurrences"] = occurrences[-MAX_OCCURRENCES:]
    meta["last_seen"] = now
    if "closing_summary" in updates:
        meta["closed_at"] = now
    sections.update(updates)
    saved = _save(platform, run.team, meta, sections)
    return {
        "fingerprint": fp,
        "team": run.team,
        "artifact": saved["name"],
        "version": saved["version"],
        "created": created,
        "new_occurrence": previous is None,
        "occurrences": meta["occurrence_count"],
        "kind": meta["kind"],
        "state": meta["state"],
        "jira": meta.get("jira"),
        "next": (
            f"The record's Jira issue is {meta['jira']}: add this occurrence there with incident_jira and a comment."
            if meta.get("jira")
            else "A member of the team confirms the record in chat; its Jira issue follows the merge of its pull "
            "request on the control repository."
        ),
    }


# incident_jira ----------------------------------------------------------------------------------------------------


def _footer(run: "Run") -> str:
    return f"Raised by operations_agent, run {run.run_id}; the platform sends no other notification."


async def incident_jira(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    try:
        fp = check_fingerprint(args.get("fingerprint"))
    except Exception:
        raise ToolError("invalid_argument", "fingerprint is the record's, such as alert-sdlc-ui-1a2b3c4d") from None
    comment = _text(args, "comment")
    jira, entry = _jira(platform, run)
    label = f"sdlc-fp-{fp}"
    existing = await _call(lambda: jira.find_by_label(entry["project"], label))
    found = _load(platform, run.team, fp)

    if comment:
        if not existing:
            raise ToolError("not_approved", f"{fp} has no Jira issue yet: a member confirms it and a person merges it")
        key = existing[0].key
        await _call(lambda: jira.add_comment(key, f"{comment}\n\n{_footer(run)}"))
        return {"fingerprint": fp, "key": key, "url": existing[0].url, "how": "commented"}

    control = _control(platform, run)
    record = await _call(lambda: read_record(control, fp))
    kind = record["kind"]
    meta = record["meta"]
    if existing:
        key, url, how = existing[0].key, existing[0].url, "existing"
    else:
        issue_type = (entry.get("issue_types") or {}).get(kind) or ("Task" if kind == "incident" else "Bug")
        merged_url = record.get("url") or ""
        description = "\n\n".join(
            part
            for part in (
                record["content"].strip(),
                f"Approved by {record.get('merged_by')} merging {merged_url or record['path']}."
                if record.get("merged_by")
                else "",
                _footer(run),
            )
            if part
        )
        title = str(meta.get("title") or (found or {}).get("meta", {}).get("title") or fp)

        def create():
            return jira.create_issue(
                entry["project"], issue_type, record_title(kind, title), description, labels=[f"sdlc-{kind}", label]
            )

        issue = await _call(create)
        key, url, how = issue.key, issue.url, "created"
        if merged_url:
            await _call(lambda: jira.add_web_link(key, merged_url, f"{kind} {fp}"))
        text = f"Jira issue [{key}]({url}) was created from this {kind}.\n\n_operations_agent, run {run.run_id}_"
        await _call(lambda: control.client.comment(int(record["pull_request"]), text))
    artifact = None
    if found:
        state = found["meta"]
        if state.get("state") != "confirmed" or state.get("jira") != key:
            state.update({"state": "confirmed", "jira": key, "kind": kind})
            artifact = _save(platform, run.team, state, found["sections"])["version"]
    return {
        "fingerprint": fp,
        "kind": kind,
        "key": key,
        "url": url,
        "how": how,
        "pull_request": record.get("pull_request"),
        "artifact_version": artifact,
    }


# commit_comment ---------------------------------------------------------------------------------------------------


async def commit_comment(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    target = declared(run, args, ("service",))
    revision = args.get("revision")
    body = args.get("body")
    if not isinstance(revision, str) or not revision:
        raise ToolError("invalid_argument", "revision is one of the service's revisions")
    if not isinstance(body, str) or not body.strip() or len(body) > 20_000:
        raise ToolError("invalid_argument", "body is the comment's Markdown (at most 20,000 characters)")
    if not target["source_repo"]:
        raise ToolError("constraint_denied", f"{target['name']} declares no source_repo to report to")
    found = next((r for r in await revisions(platform, target, 20) if r["name"] == revision), None)
    if not found:
        raise ToolError("not_found", f"{revision} is not one of {target['name']}'s recent revisions")
    if not found["commit"]:
        raise ToolError("constraint_denied", f"{revision}'s image is not tagged with a commit")
    client, entry, _, _ = _target(platform, run, target["source_repo"])
    if not hasattr(client, "commit_comment"):
        raise ToolError("not_supported", "commit comments need a GitHub repository for now")
    text = f"{body.strip()}\n\n_operations_agent, run {run.run_id}: {target['name']} revision {revision}_"

    def post() -> dict[str, Any]:
        sha = client.commit(found["commit"])
        url = client.commit_comment(sha, text)
        pulls = client.commit_pull_requests(sha)
        pr = None
        if pulls:
            pr = {"number": pulls[0].number, "url": client.comment(pulls[0].number, text)}
        return {"repo": entry["repo"], "commit": sha, "url": url, "pull_request": pr}

    return await _call(post)


SERVICE = {"type": "string", "description": "A Cloud Run service the team declares."}
JOB = {"type": "string", "description": "A Cloud Run job the team declares."}
PROJECT = {"type": "string", "description": "Its project, when several of the team's projects have the name."}

RECORD_SCHEMA = {
    "service": SERVICE,
    "job": JOB,
    "project": PROJECT,
    "source": {
        "enum": list(SOURCES),
        "description": "What found it: an alert, a failed rollout, a deployment that "
        "got worse, or a failed job execution.",
    },
    "policy": {"type": "string", "maxLength": 300, "description": "The alert policy's name (alerts only)."},
    "kind": {
        "enum": list(RECORD_KINDS),
        "description": "incident (a service impaired) or bug (a defect with a "
        "likely cause in a change); by default from the source.",
    },
    "title": {"type": "string", "maxLength": 150},
    "summary": {"type": "string", "maxLength": MAX_TEXT},
    "impact": {"type": "string", "maxLength": MAX_TEXT},
    "evidence": {"type": "array", "maxItems": MAX_LIST, "items": {"type": "string", "maxLength": MAX_ITEM}},
    "suspected_change": {"type": "string", "maxLength": MAX_TEXT},
    "reproduce": {"type": "string", "maxLength": MAX_TEXT},
    "links": {"type": "array", "maxItems": MAX_LIST, "items": {"type": "string", "pattern": URL.pattern}},
    "closing_summary": {"type": "string", "maxLength": MAX_TEXT, "description": "The post-incident summary."},
    "note": {"type": "string", "maxLength": 300, "description": "A few words on this occurrence."},
}

__all__ = ["RECORD_SCHEMA", "commit_comment", "fingerprint", "incident_jira", "incident_record"]
