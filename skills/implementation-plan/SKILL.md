---
name: implementation-plan
description: Plan how one target repository implements an approved design - the files that change, the order of work, the risks and how the change is proven - for a person to approve before any code is written. Use in ci_workflow_agent's plan workflow.
---

# Implementation plan

Write the plan for one target repository. The user approves it in chat and it is committed to the feature's branch
on the team's control repository; a person approves the feature, its design and its plans by merging the feature's
pull request into main. Only then is anything implemented, and the implementation is checked against it.

## Inputs

- The approved design specification and the feature it is for, given in the message. Use the Jira keys of the
  feature and its stories.
- The target repository's code at its default branch (repo_list, repo_read_file without a ref): the repository has
  no branch for the feature yet; it is created when the plan is implemented. Read the files the design touches, the
  tests next to them, and the build files. Read what you need, not everything.

## The plan

```markdown
# <Feature key>: plan for <owner/repo>

| | |
|---|---|
| Design | features/<control-id>/design.md |
| Stories | <KEY-1>, <KEY-2> |
| Repository | owner/repo (changes on agentic-sdlc/feature/<control-id>) |

## Summary
## Changes
| File | Change | Story |
|---|---|---|
| src/payments/refunds.py | New: `refund(payment_id, amount) -> Refund` | KEY-1 |
## Order of work
1. ...
## Tests
- The tests that prove each story, and where they go. For a bug fix, the failing test first.
## Risks
## Out of scope
## Open questions
```

Rules:

- Only this repository's part of the design. Name the files exactly as they are (or will be) in the repository.
- Every story the design maps to this repository appears in Changes or Tests. A story you cannot cover is an open
  question, not a silent gap.
- Prefer what exists: extend the code and test patterns the repository already uses, and say which.
- If the design leaves a choice the code needs, or contradicts the code, write it as an open question; do not
  guess. Open questions block implementation until a person answers them on the pull request.
- Small, ordered steps a reviewer can check. No code beyond short signatures.
- Return only the plan's Markdown.
