---
type: Functional Requirement
title: "Artifact ownership"
description: "An artifact belongs to the user whose run produced it and is readable only by that user."
tags: [requirement, artifacts]
status: draft
x-area: ART
x-priority: must
x-implementation: built
---

# Statement

The system shall give each artifact one owner, the user whose run produced it, and let only that owner list, read and delete it; a team artifact belongs to a team instead, and only that team's members may list and read it.

# Acceptance criteria

- A read by anyone else is answered as not found and audited ([FR-AUTHZ-008](FR-AUTHZ-008.md)).
- A user cannot share an artifact with a team or another user.
- Team artifacts are written only by the system identity through event_agent_mcp, under `artifacts/teams/<team>/` in the
  artifact bucket; user_agent_mcp lists them, marked with their team, beside the user's own for every team the user is in, and
  audits each read with the user and the team. No user changes or deletes one; they are kept 30 days after the last
  update ([DEC-0030](../../decisions/DEC-0030.md) (accepted)).
- Artifacts of scheduled and event-triggered runs belong to the system identity and are reached only through event_agent_mcp ([FR-AGT-004](FR-AGT-004.md)).

# Notes

There is no explicit sharing, for per-user isolation. Results of unattended runs go back to the downstream systems ([FR-TRIG-003](FR-TRIG-003.md)); the first team artifacts are operations_agent's incident and bug records ([FR-SDLC-010](FR-SDLC-010.md)).
