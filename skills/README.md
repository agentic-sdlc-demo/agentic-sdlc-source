# Skills

Instructions for user_agent's and ci_workflow_agent's drafting, implementing and reviewing steps, in the SKILL.md
format ([Skill Library](../spec/components/skill-library.md); FR-SKILL-001, FR-SDLC-002 to FR-SDLC-007,
FR-SDLC-011).

## How they are used

```mermaid
flowchart LR
  S[skills/NAME/SKILL.md] -- "staged by deploy.py" --> UA[user_agent engine]
  S -- "staged by deploy.py" --> CI[ci_workflow_agent engine]
  UA --> D1[Drafters: features, design, plan]
  UA --> R1[Seven fresh-context reviewers]
  CI --> D2[Implementer]
  CI --> R2[Security and quality reviewers]
```

Each workflow step loads its skill as its instruction. Drafters see the conversation's brief; reviewers see only the
written document (the Elephant-Goldfish Model).

| Skill | Used by |
|---|---|
| `brainstorm` | The brainstorm step before drafting features: a short brief |
| `features-and-stories` | Drafting a feature and its user stories from an idea, ticket or bug |
| `design-specification` | Drafting a design specification from an approved feature and its stories |
| `implementation-plan` | user_agent: `plan-<repo>.md` for one target repository from an approved design |
| `implementation` | ci_workflow_agent: implementing a merged plan with tests through the Code Workspace, and addressing review findings in a revision |
| `review-security-code`, `review-quality-code` | ci_workflow_agent's reviews of a pull request: findings with a severity (`blocker`, `major`, `minor`, `info`), location, evidence and fix |
| `ops-alert-triage`, `ops-alert-closed` | operations_agent: diagnosing an opened alert with evidence, and the post-incident summary of a closed one |
| `ops-deployment-check`, `ops-deployment-failed`, `ops-job-failure` | operations_agent: a new revision against the period before it, and the likely cause of a failed rollout or job execution |
| `review-structure`, `review-style`, `review-clarity`, `review-design`, `review-readiness`, `review-technical-detail`, `review-simplicity` | The fresh-context reviewers of a document |

The document reviewers are adapted from the Elephant-Goldfish Model's Goldfish reviewers (Apache-2.0); see
[NOTICE](NOTICE). They return one shape, so a workflow can merge and de-duplicate findings:

```json
{"findings": [{"severity": "blocker|major|nit", "location": "section or line", "problem": "...", "suggestion": "..."}]}
```

## Build and test

`interactive_agents/user_agent/tests/test_skills.py` loads every skill with ADK's loader and checks the reviewers'
shared contract: `cd interactive_agents/user_agent && uv run pytest tests/test_skills.py`.

## Deploy

Skills ship inside the engines: after a change here, redeploy user_agent and/or ci_workflow_agent with their
`deploy.py` ([Deploying](../docs/gcp-deployment.md#6-agent-runtime-engines)). Locally, `SDLC_SKILLS_DIR` points an
agent at another folder.

Per-team extensions of these skills ([DEC-0020](../spec/decisions/DEC-0020.md), accepted, not yet built) will live in
the team's configuration, not here.
