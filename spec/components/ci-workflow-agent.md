---
type: Component
title: "ci_workflow_agent"
description: "The event-based agent for code: turns a merged design specification into a plan and then a pull request, and runs two review workflows on pull requests: security vulnerability analysis and quality assurance analysis."
tags: [component, execution, events]
status: draft
x-layer: execution
x-folder: event_based_agents/ci_workflow_agent/
x-depends-on: [/components/agent-runtime, /components/event-agent-mcp, /components/skill-library, /components/observability, /components/code-workspace]
x-satisfies: [/requirements/functional/FR-TRIG-004, /requirements/functional/FR-TRIG-003, /requirements/functional/FR-IDN-004, /requirements/non-functional/NFR-OBS-003, /requirements/non-functional/NFR-ARCH-003, /requirements/non-functional/NFR-ARCH-005, /requirements/non-functional/NFR-HOST-001, /requirements/functional/FR-SDLC-001, /requirements/functional/FR-SDLC-006, /requirements/functional/FR-SDLC-007, /requirements/functional/FR-SDLC-011, /requirements/functional/FR-SDLC-012]
---

# Purpose

Picks up the work once a person merges a feature's pull request into main: implements each target repository's plan as a pull request with tests ([FR-SDLC-006](../requirements/functional/FR-SDLC-006.md), [DEC-0018](../decisions/DEC-0018.md)); the plan itself is drafted with the user in [user_agent](user-agent.md). It runs two separate review workflows on every pull request in a declared repository: security vulnerability analysis ([FR-SDLC-007](../requirements/functional/FR-SDLC-007.md)) and quality assurance analysis ([FR-SDLC-011](../requirements/functional/FR-SDLC-011.md)). It also explains failed CI runs ([FR-TRIG-004](../requirements/functional/FR-TRIG-004.md)).

# Responsibilities

- Take a repository or CI event (a feature merged, a pull request opened or updated, a CI run finished or failed)
  and its metadata as the run's input, or the same event built by the event gateway from a team member's request
  over A2A, with at most a target repository and the user's feedback added; never the user's chat.
- Implementation: after the feature is merged, implement a target repository's plan with tests on
  `agentic-sdlc/feature/<control-id>` and open its pull request into the default branch; with feedback, revise the
  open one on the same branch; never merge, approve or push to a protected branch.
- Security vulnerability analysis and quality assurance analysis: two workflows, each with its own trigger,
  skills and configuration, run in fresh contexts on each pull request; never on the run that wrote the code.
- Act as the system identity, the event agents' Agent Runtime service account, and call tools only through
  [event_agent_mcp](event-agent-mcp.md).
- Deliver results back to the downstream systems the workflow declares; keep nothing a user would have to look up.
- Carry the event metadata and trace context on every call ([NFR-OBS-003](../requirements/non-functional/NFR-OBS-003.md)).

# Out of scope

- Receiving and verifying events: the [Event Gateway](event-gateway.md).
- Anything owned by a user; work for users runs on the interactive deployment.

# Interfaces

- Provides: an ADK agent (graph workflow) started by the event gateway with the event as input.
- Consumes: event_agent_mcp tools, skills, models.

# Depends on

- [Agent Runtime](agent-runtime.md)
- [event_agent_mcp](event-agent-mcp.md)
- [Skill Library](skill-library.md)
- [Observability](observability.md)
- [Code Workspace](code-workspace.md)

# Owns

- Nothing durable; run state lives in its Agent Runtime session.

# Requirements

- [FR-TRIG-004: CI workflow events](../requirements/functional/FR-TRIG-004.md)
- [FR-TRIG-003: Results of unattended runs go back to the systems involved](../requirements/functional/FR-TRIG-003.md)
- [FR-IDN-004: System identity for unattended runs](../requirements/functional/FR-IDN-004.md)
- [NFR-OBS-003: Event metadata on every trace of an unattended run](../requirements/non-functional/NFR-OBS-003.md)
- [NFR-ARCH-003: Self-contained components](../requirements/non-functional/NFR-ARCH-003.md)
- [NFR-ARCH-005: Google ADK agents and graph workflows](../requirements/non-functional/NFR-ARCH-005.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [FR-SDLC-001: Approved artifact chain](../requirements/functional/FR-SDLC-001.md)
- [FR-SDLC-006: Implementation by ci_workflow_agent](../requirements/functional/FR-SDLC-006.md)
- [FR-SDLC-007: Security vulnerability analysis of pull requests](../requirements/functional/FR-SDLC-007.md)
- [FR-SDLC-011: Quality assurance analysis of pull requests](../requirements/functional/FR-SDLC-011.md)
- [FR-SDLC-012: Jira tasks from findings](../requirements/functional/FR-SDLC-012.md)

# Realisation

- Python Google ADK agent in `event_based_agents/ci_workflow_agent/`, deployed with the other event agents to their own Agent Runtime deployment in
  europe-west3 ([DEC-0007](../decisions/DEC-0007.md)), separate from the interactive deployment.
- Code is edited and tests are run in the [Code Workspace](code-workspace.md), a Cloud Run job started through event_agent_mcp; the agent sends its changes, reads the results and iterates within the run's limits.
- Built ([DEC-0015](../decisions/DEC-0015.md), phase 5a milestone 5): a root ADK workflow routed by the run's
  session state (set by the event gateway; the message only starts it). `plan` drafts `plan-<repo>.md` per target
  repository without one, reviews it once with a fresh-context reviewer, revises serious findings and opens it into
  the feature branch; `implement` builds an approved plan in the Code Workspace and opens the implementation pull
  request, or comments on the plan's pull request why it stopped. Skills `implementation-plan` and `implementation`.
  Shares `libs/sdlc_adk` with user_agent.
- Phase 5b milestone 4 ([DEC-0018](../decisions/DEC-0018.md)): the `plan` workflow is removed (the plan is
  user_agent's). `implement` needs the plan merged into main with the feature's pull request, reads the target at its
  default branch (or, for a revision with `feedback`, at the open pull request's branch), and comments on the
  feature's pull request when it stops. `security_review` and `quality_review` read the run's pull request (the
  event's subject: its title, its description, as data, and its changed files), its CI checks and, for a feature's pull request, the design, plan and stories; one fresh-context
  reviewer (`review-security-code` or `review-quality-code`, on the review model) returns findings; findings on
  changed lines become inline comments, minor quality comments are capped by the team's setting, the review is
  posted with `pull_request_review` and the findings go to `finding_task`.
- [DEC-0021](../decisions/DEC-0021.md) milestones 1-2: the review step passes its findings to
  `pull_request_review`, which records them with the feature. A revision (feedback or a `revision` token) of an
  open implementation pull request reads the latest recorded review of each analysis of that pull request, keeps
  the findings at or above the team's `jira_min_severity` and gives them to the implementer, as data, under
  *Review findings*; its result lists each as addressed or not. With no feedback and no findings it stops
  (`nothing_to_revise`).
- [DEC-0024](../decisions/DEC-0024.md): a revision's first step
  also reads the pull request's CI checks (`pull_request_checks`) into the brief, under *CI checks*. An after-tool
  callback records each `workspace_run` (the change set's paths, pushed, commit, built, ok, the failed step), and the
  result counts a finding as addressed only when a push of the revision backs it: never for the pull request's title
  or description, never without a push, and, for a finding that names a file, only when that file was pushed. The
  result also carries `build`, the last `workspace_run`'s outcome.
- [DEC-0027](../decisions/DEC-0027.md): the implementer's brief names the target repository's lockfiles (from
  `feature_status`), which the lock step regenerates and the implementer never writes, or says there are none; the
  lockfiles a `workspace_run` pushed (`lock_files`) count as pushed paths for DEC-0024's check.
- A Dockerfile in the same form as the other components, shipping the skills, so
  [Build Packaging](build-packaging.md) packages it ([DEC-0025](../decisions/DEC-0025.md)). Its image
  runs `main()`, which only logs that the agent runs on Agent Runtime.
