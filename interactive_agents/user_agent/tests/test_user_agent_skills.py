"""The skills in `skills/` (FR-SDLC-002, FR-SDLC-003, FR-SDLC-004): every one loads with ADK's own loader, the
stage skills cover what their requirements ask for, and the reviewers share one output contract, so the review
loop can merge their findings. The skills are read from the repository; this skips outside the workspace."""

import json
import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[3] / "skills"
STAGES = {"brainstorm", "features-and-stories", "design-specification", "implementation-plan", "implementation"}
REVIEWERS = {
    "review-structure",
    "review-style",
    "review-clarity",
    "review-design",
    "review-readiness",
    "review-technical-detail",
    "review-simplicity",
}


@pytest.fixture(scope="module")
def skills():
    if not SKILLS.is_dir():
        pytest.skip("skills/ not found: not running in the workspace")
    from google.adk.skills import load_skills_from_dir

    return {s.frontmatter.name: s for s in load_skills_from_dir(SKILLS)}


CODE_REVIEWERS = {"review-security-code", "review-quality-code"}  # ci_workflow_agent's (DEC-0018)
KNOWLEDGE = {"knowledge-lookup"}  # global, brings the knowledge tools (DEC-0022)
OPS = {"ops-alert-triage", "ops-alert-closed", "ops-deployment-check", "ops-deployment-failed", "ops-job-failure"}


def test_every_skill_loads_and_is_named_after_its_folder(skills):
    assert set(skills) == STAGES | REVIEWERS | CODE_REVIEWERS | KNOWLEDGE | OPS
    for name in skills:
        assert (SKILLS / name / "SKILL.md").is_file()


def test_reviewers_share_the_findings_contract_and_credit_egm(skills):
    notice = (SKILLS / "NOTICE").read_text(encoding="utf-8")
    for name in REVIEWERS:
        skill = skills[name]
        assert skill.frontmatter.license == "Apache-2.0" and name in notice
        block = re.search(r"```json\n(.*?)\n```", skill.instructions, re.S)
        finding = json.loads(block.group(1))["findings"][0]
        assert set(finding) == {"severity", "location", "problem", "suggestion"}
        assert all(level in skill.instructions for level in ("`blocker`", "`major`", "`nit`"))
        assert "never see the conversation" in skill.instructions


def test_the_design_template_covers_what_fr_sdlc_003_asks_for(skills):
    text = skills["design-specification"].instructions
    for section in (
        "## Context",
        "## Goals",
        "## Non-goals",
        "### Components",
        "### Interfaces",
        "### Data",
        "### Flows",
        "## Alternatives considered",
        "## Security and privacy",
        "## Test approach",
        "## Rollout and operations",
        "## Risks",
        "## Open questions",
        "## Story coverage",
    ):
        assert section in text, section


def test_drafting_skills_never_write_to_jira_or_repositories_before_approval(skills):
    assert "Never create Jira issues" in skills["features-and-stories"].instructions
    assert "only after approval" in skills["design-specification"].instructions


def test_code_reviewers_return_findings_the_review_workflows_read(skills):
    for name in CODE_REVIEWERS:
        skill = skills[name]
        block = re.search(r"```json\n(.*?)\n```", skill.instructions, re.S)
        data = json.loads(block.group(1))
        assert set(data) == {"summary", "findings"}
        assert set(data["findings"][0]) == {"severity", "location", "problem", "evidence", "fix"}
        assert all(level in skill.instructions for level in ("`blocker`", "`major`", "`minor`", "`info`"))
        assert "never the run that wrote it" in skill.instructions and "do not report it again" in skill.instructions


def test_the_knowledge_skill_brings_the_knowledge_tools(skills):
    tools = skills["knowledge-lookup"].frontmatter.metadata["adk_additional_tools"]
    assert tools == ["knowledge_search", "knowledge_graph", "knowledge_read", "knowledge_sources"]


def test_the_operations_skills_end_with_the_json_their_workflows_read(skills):
    diagnosis = {"kind", "title", "summary", "impact", "evidence", "suspected_change", "reproduce", "links"}
    expected = {
        "ops-alert-triage": diagnosis,
        "ops-deployment-failed": diagnosis,
        "ops-job-failure": diagnosis,
        "ops-alert-closed": {"title", "closing_summary", "evidence"},
        "ops-deployment-check": {"outcome", "title", "summary", "evidence", "suspected_change"},
    }
    for name, keys in expected.items():
        blocks = re.findall(r"```json\n(.*?)\n```", skills[name].instructions, re.S)
        assert blocks and set(json.loads(blocks[-1])) == keys, name
