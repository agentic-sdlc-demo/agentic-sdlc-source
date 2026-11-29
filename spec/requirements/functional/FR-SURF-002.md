---
type: Functional Requirement
title: "A2A router"
description: "Gemini Enterprise, and later third-party A2A surfaces, reach user_agent through one A2A router, as the calling user."
tags: [requirement, surfaces]
status: draft
x-area: SURF
x-priority: must
x-implementation: planned
---

# Statement

The system shall provide one Agent2Agent (A2A) router in front of user_agent, through which Gemini Enterprise and, once enabled, third-party A2A surfaces run workflows and ad-hoc chat, acting as the calling user.

# Acceptance criteria

- The endpoint publishes a public agent card whose skills are user_agent's chat and its workflows; what a caller may
  start is checked when they start it, by user_agent_mcp, as on every surface ([DEC-0017](../../decisions/DEC-0017.md)).
- A request without a valid Google-issued token for a user of the organisation's Cloud Identity account is refused with 401, and no workflow is listed or started.
- A run started over A2A is reported as an A2A task that the client can poll or subscribe to until it completes.
- A run started over A2A appears in the caller's run history in sdlc_ui.
- The router verifies the user's token, issued to an OAuth client declared for an A2A surface, and then forwards the
  user to user_agent as a declared caller, as sdlc_ui does; the token is never passed on beyond the router
  ([DEC-0017](../../decisions/DEC-0017.md)).
- The endpoint is public: every request but the agent card and health needs a valid user token, or gets 401.
- The endpoint implements the latest stable A2A protocol version (1.0 when this was written), declares it in the
  agent card, and honours the `A2A-Version` header; older versions are added only for a declared client that needs one.
- The agent card declares an OAuth 2.0 security scheme with Google's authorization and token endpoints, so any A2A client can run the sign-in flow without platform-specific code.

# Notes

Gemini Enterprise uses the router first ([FR-SURF-003](FR-SURF-003.md)); every other surface that speaks A2A, such as
Microsoft Copilot through Copilot Studio, uses the same router ([FR-SURF-005](FR-SURF-005.md)). Gemini Enterprise
speaks A2A v0.3, which the router serves alongside 1.0 for that declared client ([DEC-0017](../../decisions/DEC-0017.md)).

# Citations

[1] [Announcing A2A 1.0](https://raw.githubusercontent.com/a2aproject/A2A/main/docs/announcing-1.0.md)
[2] [What's new in A2A v1](https://raw.githubusercontent.com/a2aproject/A2A/main/docs/whats-new-v1.md)
