---
type: Functional Requirement
title: "Design specification hand-off"
description: "When the user hands a design specification to implementation, user_agent opens a pull request with it as design.md on the team's control repository, as the user; a person merging it approves it and approves it for the implementation plan."
tags: [requirement, sdlc, agents]
status: draft
x-area: SDLC
x-priority: must
x-implementation: built
---

# Statement

The system shall, when the user hands a design specification to implementation, have user_agent open a pull request
with it on the team's control repository with the user's own connection; merging it is the approval and the
hand-off.

# Acceptance criteria

- On the user's approval in chat, `features/<control-id>/design.md` is committed to the feature's branch
  `agentic-sdlc/feature/<control-id>` on the team's control repository, with the approver and the time in its front
  matter. The design needs its feature approved and its branch opened first.
- The commit is made with the user's own connection ([FR-CONN-001](FR-CONN-001.md)), so it is the user's.
- No pull request is opened for the design alone: once the plans are final too, the feature's one pull request
  `[agentic-sdlc] <feature name or summary>` takes the branch into main, and a person merging it approves the
  feature, its design and its plans together ([DEC-0018](../../decisions/DEC-0018.md)).
- user_agent's implementation plan starts from the design on the feature branch ([FR-SDLC-006](FR-SDLC-006.md)).
- The design is not committed to a product repository.
- The event-based agents never read the user's artifact store; the control repository and Jira are their only
  channels ([FR-AUTHZ-008](FR-AUTHZ-008.md)).

# Notes

Changed by [DEC-0018](../../decisions/DEC-0018.md) (accepted): approval in chat and one merge to main per feature,
instead of a pull request into the feature branch. Decided in [DEC-0012](../../decisions/DEC-0012.md) (accepted), which replaces the design pull request of [DEC-0008](../../decisions/DEC-0008.md).

# Citations

[1] [The AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook)
