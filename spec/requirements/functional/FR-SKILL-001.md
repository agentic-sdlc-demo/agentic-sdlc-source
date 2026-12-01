---
type: Functional Requirement
title: "Skill packages"
description: "Agent know-how ships as versioned global skill packages, which a team extends with its own additions, instructions and document templates."
tags: [requirement, skills]
status: draft
x-area: SKILL
x-priority: must
x-implementation: planned
---

# Statement

The system shall provide skills as versioned global instruction packages, and let each team extend them with team
additions, an addendum to the agents' instructions and templates for the documents the agents draft, served only
for that team's chats and runs.

# Acceptance criteria

- Skill names are globally unique.
- A team add-on extends a global skill for that team's chats and runs only; it comes after the global skill and
  before the platform's fixed rules, which it cannot change. Overriding a whole global skill is not offered for now.
- A team may add an instructions addendum, used by every agent working for the team.
- A team may add skills of its own, named `<team>-<words>` so they never shadow a global skill, listed and loaded
  only in that team's context; a team skill uses only tools the team is given and adds no access ([DEC-0023](../../decisions/DEC-0023.md)).
- A team may replace the structure of the feature, design specification and implementation plan documents with
  its own templates; the skill's rules still apply, and a template that drops a heading they need is refused.
- Fresh-context reviewers get the team's addition to their own skill, not the team's instructions addendum.
- The knowledge-lookup skill is global and cannot be extended by a team ([DEC-0022](../../decisions/DEC-0022.md)).
- A team's additions, instructions, templates and skills are never served for another team's chat or run.
- Skills use the latest stable SKILL.md package format.

# Notes

Changed by [DEC-0020](../../decisions/DEC-0020.md) (accepted 2026-11-30): team content is declared in
`config/env/<env>/teams/<team>/`.
