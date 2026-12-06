"""What the workflows ask the user (FR-HUM-001, FR-SDLC-004): each question says what is being decided, about which
document, and what happens next.

Every question has two forms. `summary` is the question alone, for sdlc_ui, which offers buttons and checkboxes.
`message` adds how to answer in words, for surfaces where the user types the answer (Gemini Enterprise)."""

import re
from typing import Any

DOCUMENTS = {
    "features": "feature and its user stories",
    "design": "design specification",
    "plan": "implementation plan",
}
REVIEWER_NAMES = {
    "review-structure": "Structure",
    "review-style": "Writing style",
    "review-clarity": "Clarity for a new reader",
    "review-design": "Design decisions",
    "review-readiness": "Readiness to build",
    "review-technical-detail": "Technical detail",
    "review-simplicity": "Simplicity",
}
SEVERITY_ORDER = {"blocker": 0, "major": 1, "nit": 2}
PREVIEW_CHARS = 6000
HEADING = re.compile(r"^#\s+(.+?)\s*$", re.M)


def title_of(document: str) -> str:
    """The document's first top-level heading, without a `Feature:` prefix; empty if it has none."""
    match = HEADING.search(document or "")
    return re.sub(r"^Feature:\s*", "", match.group(1)).strip() if match else ""


def reviewer_name(reviewer: str) -> str:
    return REVIEWER_NAMES.get(reviewer, reviewer.removeprefix("review-").replace("-", " ").capitalize())


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one)}"


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def counts_of(findings: list[dict[str, Any]]) -> dict[str, int]:
    return {s: sum(1 for f in findings if f.get("severity") == s) for s in SEVERITY_ORDER}


def review_question(doc_kind: str, title: str, round_: int, findings: list[dict[str, Any]], ask_at: int) -> dict:
    """The question after a review round with findings: summary, message and the payload's context."""
    counts = counts_of(findings)
    what = DOCUMENTS.get(doc_kind, "document")
    named = f"{what} “{title}”" if title else what
    found = _join(
        [
            text
            for n, text in (
                (counts["blocker"], _count(counts["blocker"], "must-fix finding", "must-fix findings")),
                (counts["major"], _count(counts["major"], "should-fix finding", "should-fix findings")),
                (counts["nit"], _count(counts["nit"], "minor suggestion", "minor suggestions")),
            )
            if n
        ]
        or ["no findings"]
    )
    reviewers = len({f.get("reviewer") for f in findings})
    summary = (
        f"Round {round_} review of the {named}: {found} from {_count(reviewers, 'reviewer', 'reviewers')}. "
        "I have ticked the must-fix and should-fix ones. Untick any you disagree with, add minor ones or notes of your "
        "own, and I will revise the document and review it again."
    )
    if round_ >= ask_at:
        summary += (
            f" This is already round {round_}: if what is left does not matter to you, keeping the document as it is "
            "is fine."
        )
    message = (
        summary + " Reply with the findings to apply (for example “F1, F3”, or “all”) and any notes, or “keep” to "
        "leave the document as it is."
    )
    return {
        "summary": summary,
        "message": message,
        "document": {"kind": what, "title": title},
        "counts": counts,
    }


def team_scope_question(current: str, wanted: str) -> dict:
    summary = (
        f"This chat is working for team {current}, and this request is for team {wanted}. Switch the chat to "
        f"{wanted}? Knowledge search, Jira and repositories will then be those of team {wanted}."
    )
    return {"summary": summary, "message": summary + " Reply “yes” to switch or “no” to stay."}


def scope_change_question(current: str, wanted: str) -> dict:
    """Setting, switching or clearing the chat's team scope (DEC-0020); empty means broad search."""
    if not wanted:
        summary = (
            f"Return this chat from team {current}'s scope to broad search? Knowledge search will cover every source "
            "you may read, and team instructions and skills no longer apply."
        )
    elif not current:
        summary = (
            f"Work in team {wanted}'s scope? Knowledge search, Jira and repositories will then be team {wanted}'s, "
            "with its instructions and skills."
        )
    else:
        return team_scope_question(current, wanted)
    return {"summary": summary, "message": summary + " Reply \u201cyes\u201d or \u201cno\u201d."}


def approval_question(doc_kind: str, data: dict[str, Any]) -> dict:
    """Approving a reviewed design or plan before it is committed to the feature's branch (DEC-0018)."""
    content = str(data.get("content") or "")
    title = title_of(content)
    feature = data.get("control_id") or "the feature"
    if doc_kind == "plan":
        subject = f"the implementation plan for {data.get('repo') or 'this repository'}"
    else:
        subject = f"the design “{title}”" if title else "this design"
    summary = (
        f"Approve {subject}? I will commit it as you to the branch of {feature}. Nothing reaches main until someone "
        "merges the feature's pull request."
    )
    preview = content if len(content) <= PREVIEW_CHARS else content[:PREVIEW_CHARS].rstrip() + "\n\n…"
    return {
        "summary": summary,
        "message": summary + " Reply “yes” to approve or “no” to stop here.",
        "document": {"kind": DOCUMENTS.get(doc_kind, "document"), "title": title, "preview": preview},
    }


def merge_question(published: dict[str, Any], reason: str | None) -> dict:
    url = (published.get("pull_request") or {}).get("url") or ""
    feature = published.get("control_id") or "this feature"
    where = f" ({url})" if url else ""
    opened = (
        f"A pull request for {feature} was already open, so I did not open another{where}."
        if published.get("already_open")
        else f"I opened a pull request for {feature} on your team's control repository{where}."
    )
    summary = (
        f"{opened} Someone on your team needs to review and merge it; I carry on once it is merged. Cancelling stops "
        "here and leaves the pull request open."
    )
    if reason:
        summary = f"It is not approved yet: {reason}. " + summary
    return {"summary": summary, "message": summary + " Reply “merged” once it is merged, or “cancel”."}


def record_question(record: dict[str, Any]) -> dict:
    """Confirming an incident or bug record before it goes to the control repository (DEC-0030)."""
    kind, title = record.get("kind") or "incident", record.get("title") or record.get("fingerprint") or "this record"
    summary = (
        f"Confirm the {kind} “{title}” for team {record.get('team')}? I will commit it as you to the team's control "
        f"repository and open a pull request into main. When someone merges it, one Jira {kind} issue is created from "
        "it; closing it unmerged writes nothing."
    )
    content = str(record.get("content") or "")
    preview = content if len(content) <= PREVIEW_CHARS else content[:PREVIEW_CHARS].rstrip() + "\n\n…"
    return {
        "summary": summary,
        "message": summary + " Reply “yes” to confirm or “no” to stop here.",
        "document": {"kind": kind, "title": title, "preview": preview},
    }
