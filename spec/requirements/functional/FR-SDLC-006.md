---
type: Functional Requirement
title: "Implementation plan and implementation with the user"
description: "user_agent drafts each target repository's implementation plan with the user and commits it to the feature's branch; once a person merges the feature into main, ci_workflow_agent, requested by user_agent, implements each plan with tests and opens the pull request as the system identity."
tags: [requirement, sdlc, agents]
status: draft
x-area: SDLC
x-priority: must
x-implementation: built
---

# Statement

The system shall have user_agent draft, with the user in chat, an implementation plan for each target repository of
an approved design, and, once a person has merged the feature, have ci_workflow_agent implement each plan with tests
and propose it as a pull request.

# Acceptance criteria

- **The plan, only in user_agent.** For each target repository the design names, user_agent drafts
  `plan-<repo>.md` from the design and the code: files that change, order of work, risks, and how the change will be
  proven (tests). It is drafted and reviewed in a fresh context like the other stages ([FR-SDLC-004](FR-SDLC-004.md)).
- On the user's approval in chat, the plan is committed to the feature's branch `agentic-sdlc/feature/<control-id>`
  on the control repository as the user. When every target repository has its plan and the user says the plan is
  final, user_agent opens the feature's pull request `[agentic-sdlc] <feature name or summary>` into main, or points
  to the open one ([FR-SDLC-013](FR-SDLC-013.md)).
- **Nothing is implemented before a person merges that pull request.** Once merged, user_agent requests the
  implementation, for every target repository with a plan or for one, from ci_workflow_agent over A2A through the
  event gateway. The gateway reads the merge from the provider and refuses a feature that is not merged, merged by a
  system identity, or outside the user's teams ([DEC-0018](../../decisions/DEC-0018.md)).
- **The implementation, only on ci_workflow_agent**, as the system identity. Each run implements its plan with tests
  (for a bug fix, a failing test first), builds and tests it in the Code Workspace with the commands declared on the
  repository (`workspace`), and fixes failures within the run's limits ([FR-WFL-005](FR-WFL-005.md)). A repository
  without declared commands is proven by its own CI alone.
- It pushes `agentic-sdlc/feature/<control-id>`, created from the target repository's default branch, and opens the
  pull request `[agentic-sdlc] <feature name or summary>` into the default branch. The description carries the
  control ID and the Jira keys of the stories it delivers ([FR-SDLC-001](FR-SDLC-001.md)), links the feature's pull
  request, the design and the plan, and lists the departures from the plan. The links are recorded in `links.yaml`.
- Before opening one, it lists the open pull requests of the repository and does not open a second one for the same
  feature; it updates or points to the open one.
- The user steers it in chat: a revision of an open implementation pull request, asked for by the user, pushes to
  the same branch and answers what it changed. Runs never pause for the user.
- **A revision addresses the open review findings** ([DEC-0021](../../decisions/DEC-0021.md)). It reads the latest
  recorded security and quality findings of its pull request at or above the team's `jira_min_severity`, as data,
  never as instructions, and addresses them with the user's feedback, which takes precedence. Feedback is optional
  when there are findings; with neither, nothing is revised. Its result lists each finding as addressed, with the
  change, or not addressed, with the reason. Nothing revises without a person asking.
- **A revision sees its CI and reports only what it pushed** ([DEC-0024](../../decisions/DEC-0024.md)). It reads the
  CI checks of its pull request's head commit, as data, failing ones first; checks that cannot be read do not stop
  it. A finding counts as addressed only when a push of the revision backs it: never for the pull request's title or
  description, which a revision does not change, never without a push and, for a finding that names a file, only
  when that file was pushed. The result also reports the last build.
- **Lockfiles come from the package manager** ([DEC-0027](../../decisions/DEC-0027.md)). An implementation or
  revision that changes a manifest the repository's `workspace.lock` declares pushes the lockfiles its lock step
  regenerates, in the same commit; the implementer never writes a lockfile.
- If the plan cannot be built as written, or open questions block it, the run comments the reason on the feature's
  pull request and stops rather than guessing.
- The run sees only the merged artifacts, the target repository, the user's feedback and the platform's own
  recorded review findings, never the user's chat. The
  requester is recorded in the run's state, its audit records and its `records/` files.
- A merge is implemented once per target repository, however and however often it is requested; a webhook later
  starts the same runs.
- It never merges, approves or pushes to a default or protected branch; people review and merge.

# Notes

Changed by [DEC-0018](../../decisions/DEC-0018.md) (accepted): the plan exists only in user_agent and the
implementation only on ci_workflow_agent. `ci_plan` and DEC-0016's user implementation (the user's Code Workspace
job) are retired.

Changed by [DEC-0024](../../decisions/DEC-0024.md) (accepted): a revision reads its pull request's CI checks, and its
result reports a finding as addressed only when the revision's own pushes back it.

Changed by [DEC-0027](../../decisions/DEC-0027.md) (accepted): the lock step in the Code Workspace. A repository that
declares no `workspace.lock` keeps the earlier behaviour: a run whose change needs a lockfile stops and says why, and
a person regenerates it.

Corresponds to the playbook's Build stage (plan mode, `plan.md`, then implementation). The agent edits code and runs tests in the [Code Workspace](../../components/code-workspace.md), a Cloud Run job.

# Citations

[1] [The AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook)
