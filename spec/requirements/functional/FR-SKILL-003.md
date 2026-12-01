---
type: Functional Requirement
title: "Skills load on demand"
description: "Agents start with only the name and description of each skill they may use and load a skill's instructions and tools when they need it."
tags: [requirement, skills, agents]
status: draft
x-area: SKILL
x-priority: must
x-implementation: planned
---

# Statement

The system shall give each agent, when it starts, only the name and description of the skills it may use, and
load a skill's instructions, and any tools it brings, when the agent asks for it.

# Acceptance criteria

- A chat starts with the global chat skills (`knowledge-lookup`, `brainstorm`) and, in a team's context, the team's
  own skills, as names and descriptions only.
- A skill's instructions and tools are in the agent's context only after the agent loads it.
- A workflow step keeps its own stage skill in its instruction; every other skill it may use is loaded on demand.
- A team's skills are listed and can be loaded only in that team's context.
- Loading a skill never adds access: its tools stay subject to the caller's effective policy.

# Notes

From [DEC-0023](../../decisions/DEC-0023.md).
