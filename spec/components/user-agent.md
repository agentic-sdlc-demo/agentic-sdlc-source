---
type: Component
title: "user_agent"
description: "The interactive agent: knowledge search and brainstorming, features and user stories added to Jira, design specifications from approved Jira items with fresh-context review, and the design pull request, acting as the user."
tags: [component, execution, agent]
status: draft
x-layer: execution
x-folder: interactive_agents/user_agent/
x-depends-on: [/components/agent-runtime, /components/workflow-engine, /components/human-tasks, /components/skill-library, /components/user-agent-mcp]
x-satisfies: [/requirements/functional/FR-AGT-005, /requirements/functional/FR-SDLC-001, /requirements/functional/FR-SDLC-002, /requirements/functional/FR-SDLC-003, /requirements/functional/FR-SDLC-004, /requirements/functional/FR-SDLC-005, /requirements/non-functional/NFR-ARCH-005, /requirements/non-functional/NFR-ARCH-006, /requirements/non-functional/NFR-HOST-001, /requirements/functional/FR-KNOW-004, /requirements/functional/FR-SDLC-013, /requirements/functional/FR-SDLC-006, /requirements/functional/FR-SKILL-002, /requirements/functional/FR-SKILL-003]
---

# Purpose

The agent users work with, from sdlc_ui and from Gemini Enterprise through the [A2A Router](a2a-router.md). It
carries an idea from conversation to an approved design and hands it to implementation. It is the *elephant* of the
Elephant-Goldfish Model: it holds the whole conversation, and its documents are reviewed by reviewers that do not.

# Responsibilities

- Knowledge search and brainstorming in ad-hoc chat with broad knowledge scope; a predefined workflow sets the
  team scope, and changing it needs the user's confirmation in chat
  ([FR-AGT-005](../requirements/functional/FR-AGT-005.md), [FR-KNOW-004](../requirements/functional/FR-KNOW-004.md)).
- Features and user stories from an idea, ticket or bug record, kept as the user's own artifact; added to Jira as
  the user once the user approves them in chat, which opens the feature's branch on the team's control repository
  ([FR-SDLC-002](../requirements/functional/FR-SDLC-002.md), [DEC-0018](../decisions/DEC-0018.md)).
- A design specification from the user's own feature artifact or a published Jira feature
  ([FR-SDLC-003](../requirements/functional/FR-SDLC-003.md)).
- Fresh-context review of each document, applying only the fixes the user chooses
  ([FR-SDLC-004](../requirements/functional/FR-SDLC-004.md)).
- When the user approves a design in chat, the commit of it to the feature's branch on the team's control
  repository, with the user's own connection ([FR-SDLC-005](../requirements/functional/FR-SDLC-005.md),
  [FR-SDLC-013](../requirements/functional/FR-SDLC-013.md)).
- The implementation plan of each target repository, drafted with one fresh-context reviewer, kept as the user's own
  and committed to the feature's branch once the user approves it in chat; when the plan is final, the feature's one
  pull request `[agentic-sdlc] <feature summary>` into main, whose merge by a person approves the feature
  ([FR-SDLC-006](../requirements/functional/FR-SDLC-006.md), [DEC-0018](../decisions/DEC-0018.md)). The
  implementation is ci_workflow_agent's; DEC-0016's `implementation` and `open_implementation` stages are retired.

- Pass on the surface a session came from (`sdlc_surface` in its state, set by the A2A router) to user_agent_mcp, so
  the session gets only that surface's tools ([DEC-0017](../decisions/DEC-0017.md)).

# Out of scope

- Reviewing pull requests, deploying and operating: the event-based agents,
  [ci_workflow_agent](ci-workflow-agent.md) and [operations_agent](operations-agent.md).
- Approving its own documents: the run's own user does that.

# Interfaces

- Provides: the ADK agent and the SDLC graph workflows of the interactive deployment; chat.
- Consumes: user_agent_mcp tools (knowledge search, artifacts, connections, Jira and repository reads and writes as the user), skills,
  human tasks, Gemini on Vertex AI.

# Depends on

- [Agent Runtime](agent-runtime.md)
- [Workflow Engine](workflow-engine.md)
- [Human Tasks](human-tasks.md)
- [Skill Library](skill-library.md)
- [user_agent_mcp](user-agent-mcp.md)

# Owns

- Nothing durable; drafts are the user's artifacts, and run state lives in the session.
- A user's sessions are listed newest created first (`orderBy=create_time desc`, every page), not by `update_time`,
  which Google's documentation reports can answer 503; sdlc_ui orders the chats by their last update.

# Requirements

- [FR-AGT-005: Ad-hoc knowledge search and brainstorm chat](../requirements/functional/FR-AGT-005.md)
- [FR-SDLC-001: Approved artifact chain](../requirements/functional/FR-SDLC-001.md)
- [FR-SDLC-002: Features and user stories](../requirements/functional/FR-SDLC-002.md)
- [FR-SDLC-003: Design specification](../requirements/functional/FR-SDLC-003.md)
- [FR-SDLC-004: Fresh-context document review](../requirements/functional/FR-SDLC-004.md)
- [FR-SDLC-005: Design specification hand-off](../requirements/functional/FR-SDLC-005.md)
- [FR-SDLC-006: Implementation plan and implementation with the user](../requirements/functional/FR-SDLC-006.md)
- [NFR-ARCH-005: Google ADK agents and graph workflows](../requirements/non-functional/NFR-ARCH-005.md)
- [NFR-ARCH-006: Two MCP servers, one per class of caller](../requirements/non-functional/NFR-ARCH-006.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [FR-KNOW-004: Knowledge scope: broad in chat, team in workflows](../requirements/functional/FR-KNOW-004.md)
- [FR-SDLC-013: Team control repository](../requirements/functional/FR-SDLC-013.md)
- [FR-SKILL-002: Team context refresh](../requirements/functional/FR-SKILL-002.md)
- [FR-SKILL-003: Skills load on demand](../requirements/functional/FR-SKILL-003.md)

# Realisation

- Python, Google ADK, in `interactive_agents/user_agent/`, on the interactive Agent Runtime deployment.
- Reviewers run as ADK sub-agents with their own context, each given only the document and permitted evidence.
- Stage instructions and reviewer standards are skills in `skills/` (SKILL.md).
- Built for ad-hoc chat (phase 3): an ADK agent whose tools are user_agent_mcp's, listed for the session's
  user; it answers from knowledge search with cited links and saves artifacts when the user agrees. A chat is
  titled from its first message.
- Built (phase 4a milestone 3): four ADK graph workflows, which the chat agent calls as tools, in an ADK `App`
  that is resumable, so a workflow waiting for the user continues with the answer
  ([DEC-0012](../decisions/DEC-0012.md)):
  - `features_and_stories` and `design_specification` draft with the stage skill and run the review loop; the
    draft is returned for the user to save as their own artifact, and nothing is written elsewhere. A design from
    the user's own feature checks nothing; from a Jira key or control ID it needs the feature approved on the
    team's control repository and recorded in Jira.
  - The review loop: the seven reviewers run in parallel as single-turn agents that receive only the document (and
    the stories it must satisfy), never the conversation, with read-only tools; their JSON findings are merged and
    numbered. A round without blockers or majors repeats until two in a row; otherwise the user chooses which
    findings to apply (`adk_request_input`), a reviser applies them, and the next round starts; from round five the
    question says so ([FR-SDLC-004](../requirements/functional/FR-SDLC-004.md)).
  - `publish_feature`, `hand_off_design` and `hand_off_plan`, only when the user asks: the user's approval in chat
    (a card), then the commit to the feature's branch, the Jira issues or the design's link to its Jira feature
    ([DEC-0018](../decisions/DEC-0018.md)). `finalize_feature` opens the feature's pull request into main, waits for
    the user to say it is merged and checks the merge through user_agent_mcp (back to waiting while it is not).
  - Every workflow first sets the run's team (`sdlc_team` in session state, sent as `X-SDLC-Team`): changing a
    chat's team needs the user's yes, and a team the user is not in is refused by user_agent_mcp and the previous
    scope restored ([FR-KNOW-004](../requirements/functional/FR-KNOW-004.md)).
  - Deterministic steps call user_agent_mcp directly as the session's user (`McpCaller`), so approvals are checked
    by the server. The skills ship inside the package (`user_agent/skills`, copied by `deploy.py`).
  - Tested in ADK with a scripted model and a faked user_agent_mcp; the answers come back through sdlc_ui in
    milestone 4.
- `publish_feature` ([DEC-0013](../decisions/DEC-0013.md)): lists the project's open epics and asks the user, in one
  card, to approve the feature and its stories and choose its epic (or confirm the proposed one); then opens the
  feature's branch, creates the Jira hierarchy and records the target repositories. A retry with the control ID asks
  nothing and reuses what exists. `hand_off_design` needs the opened feature and commits the design to its branch.
  The features skill searches open Jira issues and names the epic, an open feature it extends and duplicate stories.
- Phase 5b milestone 6 ([DEC-0018](../decisions/DEC-0018.md)): `request_implementation`, `revise_implementation`,
  `request_reviews` and `run_status` ask the event gateway's `/a2a` with user_agent's ID token for the gateway and the
  session's user and origin surface (`libs/sdlc_adk.A2AClient`, `SDLC_EVENTS_URL`), keep the task IDs in the session
  (`sdlc_runs`) and return at once. Only the subject (the feature's merged pull request, an open pull request) and the
  user's feedback leave the chat. `finalize_feature` requests the implementation once it sees the merge.
- [DEC-0021](../decisions/DEC-0021.md) milestone 2: `revise_implementation` takes optional feedback and
  sends a `revision` token of its own, so each revision a person asks for is a run; the revision addresses the
  open review findings, and `run_status` shows which it addressed.
- Phase 6 milestone 4 ([DEC-0030](../decisions/DEC-0030.md)): `confirm_record` reads an incident or bug record of the team (a team artifact),
  asks the user to confirm it in a card (the kind, title or text changed only when the user says so) and has
  user_agent_mcp open its pull request on the control repository as the user; `request_record_issue`, once that pull
  request is merged, asks the event gateway's `/a2a` for `confirm` (`{skill: confirm, repository, number}`), so
  operations_agent writes the Jira issue.
- Knowledge ([DEC-0022](../decisions/DEC-0022.md)): in chat, the knowledge tools come only with the `knowledge-lookup` skill, through ADK's
  `SkillToolset` (listed in the instruction, loaded on demand); the main toolset leaves them out. Drafters,
  reviewers and revisers are single-turn: they get the knowledge tools directly and the skill's text before the
  fixed rules. `hand_off_design` sends the design's `Knowledge tags` row to `control_publish`, which keeps the
  team's tags, and reports what was kept and dropped.
- Team context and skills on demand ([DEC-0020](../decisions/DEC-0020.md), [DEC-0023](../decisions/DEC-0023.md)):
  the session's team context is kept in state (`sdlc_team_context`, written only by the agent), fetched from
  `team_context` when a scope is set and again when it is older than 5 minutes or of another team, and removed
  in broad scope. Each instruction is composed at each model call: the global skill, the team's extension, the
  team's template (drafters), the team's instructions (not reviewers), the fixed rules last. `TeamSkills` lists
  the global skills offered (chat: `knowledge-lookup`, `brainstorm`; steps: `knowledge-lookup`) and the team's
  own, by name and description, one ADK `SkillToolset` per team and configuration version; a skill's text and
  tools come when the model loads it, and a scope change puts the previous team's loaded skills away. Workflow
  steps keep their stage skill inline. `set_team_scope` sets a team or `none` (broad search) after the user
  confirms.
