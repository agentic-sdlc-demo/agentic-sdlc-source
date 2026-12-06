---
type: Component
title: Control Repository
description: The shared rules of a team's sdlc-control repository - feature branches, where each artifact lives, who approved it, and the record of every write made from it - used by both MCP servers.
tags: [component, capability, audit]
status: draft
x-layer: capability
x-folder: libs/sdlc_control/
x-depends-on: [/components/connectors]
x-satisfies: [/requirements/functional/FR-SDLC-001, /requirements/functional/FR-SDLC-013, /requirements/functional/FR-CONN-004, /requirements/non-functional/NFR-ARCH-003]
---

# Purpose

Both MCP servers act on a team's control repository: [user_agent_mcp](user-agent-mcp.md) as the user (features,
designs) and [event_agent_mcp](event-agent-mcp.md) as the system identity (plans, implementation records). The rules
of that repository are the same for both, so they live once, in `libs/sdlc_control`
([DEC-0012](../decisions/DEC-0012.md), [DEC-0013](../decisions/DEC-0013.md), [DEC-0015](../decisions/DEC-0015.md),
[DEC-0018](../decisions/DEC-0018.md)).

# Responsibilities

- The layout: `features/<control-id>/feature.md`, `design.md`, `plan-<repo>.md` and `links.yaml` on the feature's
  one branch `agentic-sdlc/feature/<control-id>` ([DEC-0018](../decisions/DEC-0018.md)).
- Approval in chat: each artifact is committed to the branch as the user once approved in chat, with the approver and
  the time in its front matter, written by the server (`commit_approved`). An artifact already merged into main is
  never changed again.
- The feature's pull request: `[agentic-sdlc] <feature summary>` from the branch into main, only once the feature, the
  design and a plan for every target repository are approved there, never a second one (`open_feature`).
- Merged: an artifact on main, last changed by a pull request a person merged; a merge by one of the repository's
  system accounts (machine users) never approves. The accounts are optional: with none declared, every merge
  approves and the repository's branch rules decide who may merge ([DEC-0029](../decisions/DEC-0029.md)). Only a merged plan is implemented (`require_merged`).
- The record: each write and its results appended to `links.yaml`, committed on the feature's branch, which is
  created again from main when it was deleted after the merge. Nothing is ever written to main.
- Implementations: the pull request from `agentic-sdlc/feature/<control-id>` on the target repository into its
  default branch, titled `[agentic-sdlc] <feature summary>`, with the control ID and Jira keys in its description;
  only for a merged plan, and never a second one; the change set's limits.
- Incident and bug records ([DEC-0030](../decisions/DEC-0030.md)): `incidents/<fingerprint>.md` or `bugs/<fingerprint>.md`, committed as the
  member who confirmed it in chat on `agentic-sdlc/<kind>/<fingerprint>` with one pull request into main
  (`sdlc_control.records`); approved only when a person merges it, and never changed after; its Jira issue follows.

# Out of scope

- Which repository is a team's and whose connection reaches it: the MCP servers, from configuration.
- The tools agents call: the MCP servers.

# Interfaces

- Provides: `ControlRepository(client, branch, system_accounts, by)` with `home`, `approval`, `read`, `links`,
  `record` and `open_pull_requests`; `open_plan`, `open_implementation`, `check_changes` and `ControlError`; the
  layout and branch helpers.
- Consumes: a repository connector from [Connectors](connectors.md).

# Depends on

- [Connectors](connectors.md)

# Owns

- Nothing; the control repository holds the artifacts and the record.

# Requirements

- [FR-SDLC-001: Approved artifact chain](../requirements/functional/FR-SDLC-001.md)
- [FR-SDLC-013: Team control repository](../requirements/functional/FR-SDLC-013.md)
- [FR-CONN-004: System connections](../requirements/functional/FR-CONN-004.md)
- [NFR-ARCH-003: Self-contained components](../requirements/non-functional/NFR-ARCH-003.md)
