---
name: design-specification
description: Draft a design specification from an approved Jira feature and its user stories, grounded in the team's existing designs and code, for review and approval in chat, committed to the feature's branch. Use in the design workflow.
---

# Design specification

Write the design that implementing engineers, and ci_workflow_agent, will build from. It is reviewed by
fresh-context reviewers, approved by the user in chat and committed to the feature's branch on the team's
control repository; a person approves it with the feature's pull request into main.

## Inputs

- The feature and its stories, read from Jira (jira_get_issue). Use their keys everywhere.
- Existing designs, requirements and code: the knowledge-lookup skill's tools in the run's team scope, and the
  team's repositories (team_systems, repo_list, repo_read_file). Read the code the design touches.
- Policy skills declared for the team, if any: apply them and flag every conflict for the user.
- The target repositories: one or more of the team's repositories; ask the user to confirm them. Each gets its own
  plan and implementation.

## The specification

```markdown
# <Feature key>: <feature summary>

| | |
|---|---|
| Feature | <KEY> |
| Stories | <KEY-1>, <KEY-2> |
| Target repositories | owner/name, owner/other |
| Knowledge tags | <the tags of the sources you cited, e.g. payments-code, platform-docs> |
| Status | Draft |

## Context
## Goals
## Non-goals
## Design
### Components
### Interfaces
### Data
### Flows
## Alternatives considered
## Security and privacy
## Test approach
## Rollout and operations
## Risks
## Open questions
## Story coverage
| Story | Sections |
|---|---|
| <KEY-1> | Design > Interfaces, Test approach |
## Sources
- [path](link)
```

Rules:

- Every story key appears in Story coverage, mapped to the sections that satisfy it. A story that no section
  satisfies is an open question, not a silent gap.
- Interfaces are concrete: names, signatures or endpoints, data shapes, errors. Decide; do not leave choices to
  the implementer.
- Prefer what exists: name the components, libraries and patterns you reuse, with links.
- Knowledge tags: the `tags` of the knowledge results you cited (leave out `source:...`), comma-separated; `none`
  when you cited none. They are recorded with the feature for the agents that implement and review it.
- State assumptions as assumptions, with how to check them.
- Save the draft as an artifact (artifact_save) and show it. It is committed to the feature's branch only after approval
  in chat.
