---
type: Functional Requirement
title: "Team context refresh"
description: "The team's instructions, skill additions and templates in use match the chat's current team scope and the active configuration."
tags: [requirement, skills, teams]
status: draft
x-area: SKILL
x-priority: must
x-implementation: planned
---

# Statement

The system shall rebuild an agent's team context whenever the chat's team scope is set, changed or cleared, and
pick up a newly activated configuration within 5 minutes in open chats.

# Acceptance criteria

- When a chat's team scope is set or changed, the team's instructions, skill additions, templates and skill
  catalog are used from the next model call on; skills of the previous team that were loaded are put away
  ([DEC-0023](../../decisions/DEC-0023.md)).
- When the user returns a chat to broad scope, the team context is removed: the global instructions and skills are
  used, and knowledge search covers every source the user may read.
- An open chat fetches the team context again when its copy is more than 5 minutes old.
- A run uses the team context it fetched at its start until it ends, and records its configuration version.
- Only the agent writes the team context into a session; a surface creating a session cannot set it.

# Notes

From [DEC-0020](../../decisions/DEC-0020.md).
