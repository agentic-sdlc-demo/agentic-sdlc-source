"""The tools of the security and quality reviews (DEC-0018, FR-SDLC-007, FR-SDLC-011, FR-SDLC-012, FR-TRIG-003).

A review run is about one pull request, the event's subject (`<owner>/<repo>#<number>`): it reads that pull request's
changed files and CI checks and the feature's Jira issues, and writes only about that pull request. The review is
posted by the machine user with event COMMENT, never an approval. Findings at or above the team's
`reviews.<analysis>.jira_min_severity` become one Jira Task per pull request and analysis, created with the system
Jira account; it is recorded first as a `records/` file on the feature's branch of the control repository, and a later
review of the same pull request updates the task instead of creating another. A pull request of no feature (not from
an `agentic-sdlc/feature/` branch) is reviewed, but raises no Jira task: there is no feature record to keep it on.
"""

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import yaml
from sdlc_connectors import Credential, Jira
from sdlc_control import branch_parts, jira_keys, now

from event_agent_mcp.errors import ToolError
from event_agent_mcp.tools import _call, _client, _control, _systems, _target

if TYPE_CHECKING:
    from event_agent_mcp.platform import Platform, Run

SEVERITIES = ("blocker", "major", "minor", "info")
ANALYSES = {"security_review": "security", "quality_review": "quality"}
SUBJECT = re.compile(r"^(?P<repo>[A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(?P<number>[0-9]{1,9})$")
KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,19}-[0-9]{1,9}$")
MAX_FINDINGS, MAX_COMMENTS = 60, 40
RECORDED_FIELD = 1_000  # characters of each finding's field kept in links.yaml


def _subject(run: "Run") -> tuple[str, int]:
    """The pull request the run is about: the event's subject."""
    match = SUBJECT.match(run.event.get("subject") or "")
    if not match:
        raise ToolError("constraint_denied", "this run is not about a pull request")
    return match["repo"], int(match["number"])


def _repository(platform: "Platform", run: "Run", name: Any):
    """A client for the control repository (`control`, or its name) or one of the team's product repositories."""
    control = _systems(run).get("control_repo")
    if control and isinstance(name, str) and name.lower() in ("control", control["repo"].lower()):
        client, _, _ = _client(platform, run, control)
        return client, control["repo"]
    client, entry, _, _ = _target(platform, run, name)
    return client, entry["repo"]


def _needs(client: Any, method: str) -> None:
    if not hasattr(client, method):
        raise ToolError("not_supported", "reviews need a GitHub repository for now")


async def pull_request_files(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """The files a pull request of the team's repositories changes, with their patches."""
    client, repo = _repository(platform, run, args.get("repo"))
    _needs(client, "pull_request_files")
    number = _number(args)
    files = await _call(lambda: client.pull_request_files(number))
    return {
        "repo": repo,
        "number": number,
        "files": [
            {"path": f.path, "status": f.status, "additions": f.additions, "deletions": f.deletions, "patch": f.patch}
            for f in files
        ],
    }


async def pull_request_checks(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """The pull request's head commit, title, description and branches, and the CI checks of that commit."""
    client, repo = _repository(platform, run, args.get("repo"))
    _needs(client, "check_runs")
    number = _number(args)

    def gather() -> dict[str, Any]:
        facts = client.pull_request(number)
        checks = client.check_runs(facts.head_sha) if facts.head_sha else []
        return {
            "repo": repo,
            "number": number,
            "title": facts.title,
            "description": facts.body,
            "state": facts.state,
            "head_branch": facts.head_branch,
            "base_branch": facts.base_branch,
            "head_sha": facts.head_sha,
            "review_settings": _settings(run, ANALYSES[run.subscription.get("workflow")])
            if run.subscription.get("workflow") in ANALYSES
            else {},
            "checks": [
                {"name": c.name, "status": c.status, "conclusion": c.conclusion, "summary": c.summary} for c in checks
            ],
        }

    return await _call(gather)


def _jira(platform: "Platform", run: "Run") -> tuple[Jira, dict[str, Any]]:
    """The team's default Jira project, reached with the system Jira account."""
    projects = _systems(run).get("jira") or []
    entry = next((j for j in projects if j.get("default")), projects[0] if projects else None)
    if not entry:
        raise ToolError("constraint_denied", "the team has no Jira project in this environment")
    provider = entry["provider"]
    config = (run.bundle.config.get("providers") or {}).get(provider) or {}
    token = platform.settings.system_token(provider)
    account = ((run.bundle.config.get("system") or {}).get("machine_users") or {}).get(provider)
    if not token or not account:
        raise ToolError("not_connected", f"no system connection for {provider} in this environment")
    if config.get("edition") != "cloud":
        raise ToolError("not_supported", "finding tasks need Jira Cloud for now")
    return Jira(entry["base_url"], "cloud", Credential(token, account)), entry


async def jira_read_issue(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """One issue of the team's Jira projects (a story or feature the pull request delivers)."""
    key = args.get("key")
    if not isinstance(key, str) or not KEY.match(key):
        raise ToolError("invalid_argument", "key is a Jira issue key such as PAY-12")
    projects = {j["project"] for j in _systems(run).get("jira") or ()}
    if key.rsplit("-", 1)[0] not in projects:
        raise ToolError("constraint_denied", f"{key} is not in one of the team's Jira projects")
    jira, _ = _jira(platform, run)
    issue = await _call(lambda: jira.get_issue(key))
    return issue.describe() if hasattr(issue, "describe") else {"key": issue.key, "summary": issue.summary}


def _number(args: dict[str, Any]) -> int:
    number = args.get("number")
    if not isinstance(number, int) or number < 1:
        raise ToolError("invalid_argument", "number is the pull request's number")
    return number


def _analysis(run: "Run") -> str:
    analysis = ANALYSES.get(str(run.subscription.get("workflow") or ""))
    if not analysis:
        raise ToolError("constraint_denied", "this run is not a review")
    return analysis


def _settings(run: "Run", analysis: str) -> dict[str, Any]:
    team = (run.bundle.config.get("teams") or {}).get(run.team) or {}
    return ((team.get("reviews") or {}).get(analysis)) or {}


async def pull_request_review(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """One review of the run's pull request, posted by the machine user with event COMMENT: never an approval."""
    if args.get("event", "COMMENT") != "COMMENT":
        raise ToolError("constraint_denied", "a review here only comments; people approve and merge")
    body = args.get("body")
    if not isinstance(body, str) or not body.strip() or len(body) > 60_000:
        raise ToolError("invalid_argument", "body is the review's Markdown (at most 60,000 characters)")
    comments = args.get("comments") or []
    if not isinstance(comments, list) or len(comments) > MAX_COMMENTS:
        raise ToolError("invalid_argument", f"comments is a list of at most {MAX_COMMENTS} inline comments")
    for c in comments:
        if not (isinstance(c, dict) and isinstance(c.get("path"), str) and isinstance(c.get("line"), int)):
            raise ToolError("invalid_argument", "each comment has a path, a line and a body")
    findings = _findings(args.get("findings") or [])
    analysis = _analysis(run)
    repo, number = _subject(run)
    client, _ = _repository(platform, run, repo)
    _needs(client, "review")

    def post() -> dict[str, Any]:
        facts = client.pull_request(number)
        if facts.state != "open":
            raise ToolError("conflict", f"{repo}#{number} is {facts.state or 'not open'}: nothing to review")
        text = f"{body.strip()}\n\n_{analysis} review by ci_workflow_agent, run {run.run_id}_"
        done = client.review(number, facts.head_sha, text, comments)
        return {"repo": repo, "number": number, "commit": facts.head_sha, "review": done}

    out = await _call(post)
    control_id = await _call(lambda: branch_parts(client.pull_request(number).head_branch).get("control_id"))
    if control_id:
        control = _control(platform, run)
        # The findings, structured, for a revision of the pull request to address (DEC-0021).
        kept = [{k: v[:RECORDED_FIELD] for k, v in f.items() if v} for f in findings]
        results = out | {"findings": kept}
        entry = {"action": f"{analysis}_review", "system": "repositories", "run_id": run.run_id, "results": results}
        await _call(lambda: control.record(control_id, entry))
    return out


def _findings(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > MAX_FINDINGS:
        raise ToolError("invalid_argument", f"findings is a list of at most {MAX_FINDINGS}")
    out = []
    for f in value:
        if not isinstance(f, dict) or f.get("severity") not in SEVERITIES or not isinstance(f.get("problem"), str):
            raise ToolError("invalid_argument", f"each finding has a severity ({', '.join(SEVERITIES)}) and a problem")
        out.append({k: str(f.get(k) or "")[:2_000] for k in ("severity", "location", "problem", "evidence", "fix")})
    return out


def _task_text(analysis: str, repo: str, number: int, url: str, findings: list[dict[str, str]]) -> str:
    lines = [f"The {analysis} review of {repo}#{number} found {len(findings)} finding(s) that need attention."]
    if url:
        lines.append(f"Review: {url}")
    for f in findings:
        lines.append(f"- [{f['severity']}] {f['location'] or '-'}: {f['problem']}")
        if f["fix"]:
            lines.append(f"  Fix: {f['fix']}")
    lines.append("Raised by ci_workflow_agent; the platform sends no other notification.")
    return "\n".join(lines)


async def finding_task(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """The Jira Task for the findings at or above the team's severity: recorded on the feature's branch first, then
    created, or the open one of the same pull request and analysis updated."""
    analysis = _analysis(run)
    findings = _findings(args.get("findings"))
    review_url = str(args.get("review_url") or "")[:500]
    repo, number = _subject(run)
    threshold = _settings(run, analysis).get("jira_min_severity", "major")
    raised = [f for f in findings if SEVERITIES.index(f["severity"]) <= SEVERITIES.index(threshold)]
    if not raised:
        return {"raised": False, "reason": f"no finding at or above {threshold}", "threshold": threshold}
    client, _ = _repository(platform, run, repo)
    facts = await _call(lambda: client.pull_request(number))
    control_id = branch_parts(facts.head_branch).get("control_id")
    if not control_id:
        return {"raised": False, "reason": "the pull request is not a feature's: no record to keep the task on"}
    control = _control(platform, run)
    jira, entry = _jira(platform, run)
    action = f"{analysis}_findings"

    def raise_it() -> dict[str, Any]:
        links = control.links(control_id)
        previous = next(
            (
                w
                for w in reversed(links.get("writes") or [])
                if w.get("action") == action
                and (w.get("results") or {}).get("repo") == repo
                and (w.get("results") or {}).get("pull_request") == number
                and (w.get("results") or {}).get("key")
            ),
            None,
        )
        when = datetime.now(UTC)
        path = f"records/{when:%Y}/{when:%m}/{re.sub(r'[^A-Za-z0-9._-]', '-', run.run_id)}.md"
        record = {"control_id": control_id, "run_id": run.run_id, "action": action, "at": now(), "by": control.by}
        record |= {"repo": repo, "pull_request": number, "threshold": threshold, "findings": raised}
        branch = control.writable(control_id)
        control.client.commit_file(
            path, "---\n" + yaml.safe_dump(record, sort_keys=False) + "---\n", branch, f"{control_id}: record {action}"
        )
        summary = f"[agentic-sdlc] {analysis.capitalize()} findings: {repo}#{number}"
        text = _task_text(analysis, repo, number, review_url, raised)
        if previous:
            key = previous["results"]["key"]
            jira.update_issue(key, summary, text)
            how = "updated"
        else:
            issue = jira.create_issue(entry["project"], "Task", summary, text)
            key, how = issue.key, "created"
            for story in jira_keys(links)[:20]:
                jira.link_issues(key, story)
            if facts.url:
                jira.add_web_link(key, facts.url, f"{repo}#{number}")
        results = {"repo": repo, "pull_request": number, "key": key, "how": how, "record": path}
        control.record(control_id, {"action": action, "system": "jira", "run_id": run.run_id, "results": results})
        return {"raised": True, "key": key, "how": how, "findings": len(raised), "threshold": threshold}

    return await _call(raise_it)


FINDINGS = {
    "type": "array",
    "maxItems": MAX_FINDINGS,
    "items": {
        "type": "object",
        "properties": {
            "severity": {"enum": list(SEVERITIES)},
            "location": {"type": "string", "maxLength": 500},
            "problem": {"type": "string", "minLength": 1, "maxLength": 2_000},
            "evidence": {"type": "string", "maxLength": 2_000},
            "fix": {"type": "string", "maxLength": 2_000},
        },
        "required": ["severity", "problem"],
        "additionalProperties": False,
    },
}
