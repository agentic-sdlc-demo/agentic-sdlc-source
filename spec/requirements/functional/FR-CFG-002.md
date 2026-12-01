---
type: Functional Requirement
title: "Permission diff"
description: "Reviewers see who gains or loses what between two configuration versions."
tags: [requirement, configuration]
status: draft
x-area: CFG
x-priority: should
x-implementation: built
---

# Statement

The system shall show, for two configuration versions, which users and teams gain or lose which workflows, tools, skills and data.

# Acceptance criteria

- The diff runs in CI on every configuration change and is shown to the reviewer.
- The diff can be produced locally for any two versions.
- The diff lists, per team, the instructions, skill additions, templates and team skills that changed
  ([DEC-0020](../../decisions/DEC-0020.md)).
- Changes of source `tags` or of `knowledge_tags` show as the sources each user and team gains or loses
  ([DEC-0022](../../decisions/DEC-0022.md)).
