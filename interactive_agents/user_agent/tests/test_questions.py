"""The workflows' questions say what is decided, about which document, and what happens next (FR-HUM-001)."""

from user_agent.questions import (
    approval_question,
    merge_question,
    review_question,
    reviewer_name,
    team_scope_question,
    title_of,
)

F = [
    {"id": "F1", "reviewer": "review-design", "severity": "blocker"},
    {"id": "F2", "reviewer": "review-clarity", "severity": "major"},
    {"id": "F3", "reviewer": "review-clarity", "severity": "major"},
    {"id": "F4", "reviewer": "review-style", "severity": "nit"},
]


def test_a_review_question_names_the_document_and_counts_by_severity():
    asked = review_question("design", "Refunds in days", 1, F, 5)
    assert asked["summary"].startswith(
        "Round 1 review of the design specification “Refunds in days”: 1 must-fix finding, 2 should-fix findings "
        "and 1 minor suggestion from 3 reviewers."
    )
    assert asked["counts"] == {"blocker": 1, "major": 2, "nit": 1}
    assert asked["document"] == {"kind": "design specification", "title": "Refunds in days"}
    assert "F1, F3" in asked["message"] and "“keep”" in asked["message"]
    assert "F1, F3" not in asked["summary"]  # sdlc_ui offers checkboxes instead


def test_a_late_round_says_keeping_the_document_is_fine():
    assert "already round 5" in review_question("features", "", 5, F[:1], 5)["summary"]
    assert "already round" not in review_question("features", "", 4, F[:1], 5)["summary"]
    assert "review of the feature and its user stories:" in review_question("features", "", 1, F[:1], 5)["summary"]


def test_titles_and_reviewer_names_read_as_words():
    assert title_of("intro\n# Feature: Refunds in days\n## Stories") == "Refunds in days"
    assert title_of("no heading") == ""
    assert reviewer_name("review-technical-detail") == "Technical detail"
    assert reviewer_name("review-security-code") == "Security code"


def test_approval_questions_show_what_is_approved_and_what_happens_next():
    design = approval_question("design", {"control_id": "F-1", "content": "# Refunds design\n\nBody"})
    assert design["summary"].startswith(
        "Approve the design “Refunds design”? I will commit it as you to the branch of F-1."
    )
    assert design["document"]["preview"].startswith("# Refunds design")
    plan = approval_question("plan", {"control_id": "F-1", "repo": "org/payments", "content": "x" * 7000})
    assert "implementation plan for org/payments" in plan["summary"] and plan["document"]["preview"].endswith("…")
    assert "“yes”" in plan["message"] and "“yes”" not in plan["summary"]


def test_team_and_merge_questions_explain_the_consequence():
    team = team_scope_question("taskslist", "payments")
    assert "Knowledge search, Jira and repositories will then be those of team payments" in team["summary"]
    pull = {"control_id": "F-1", "pull_request": {"url": "https://github.com/o/c/pull/4"}}
    merge = merge_question(pull, "not merged")
    assert merge["summary"].startswith("It is not approved yet: not merged. I opened a pull request for F-1")
    assert "https://github.com/o/c/pull/4" in merge["summary"] and "“merged”" in merge["message"]
