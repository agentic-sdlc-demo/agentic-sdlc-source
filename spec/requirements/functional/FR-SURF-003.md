---
type: Functional Requirement
title: "Gemini Enterprise app"
description: "Users run workflows from the Gemini Enterprise app, and the platform acts as the user signed in to Gemini Enterprise."
tags: [requirement, surfaces]
status: draft
x-area: SURF
x-priority: must
x-implementation: planned
---

# Statement

The system shall make its workflows available in the Gemini Enterprise app through agents deployed on Gemini Enterprise Platform, acting with the identity of the user signed in to Gemini Enterprise.

# Acceptance criteria

- The A2A router is registered in the organisation's Gemini Enterprise app as an A2A agent
  ([DEC-0017](../../decisions/DEC-0017.md)).
- The registration carries an OAuth authorization, so that after the user consents once Gemini Enterprise passes that user's token to the agent on each call.
- The authorization requests the `openid` and `email` scopes, so the platform can read the user ID and account from the token ([DEC-0001](../../decisions/DEC-0001.md)).
- The router verifies that token (issued to the client declared for `gemini_enterprise`) and then forwards the user
  as sdlc_ui does; the token goes no further. A call without a valid user token is refused; the router never falls
  back to its own service identity for a user ([DEC-0017](../../decisions/DEC-0017.md)).
- user_agent_mcp allows a session from Gemini Enterprise only the tools in both the `user_agent` surface's and the
  `gemini_enterprise` surface's tool groups.
- A user can start a workflow, supply its inputs in conversation and receive its result with links to its artifacts.
- A human task raised by a run started from Gemini Enterprise can be answered by the same user in the Gemini Enterprise conversation or in sdlc_ui; whichever answers first wins, and the other then shows it as answered.
- The question in Gemini Enterprise is short (approve or reject, pick findings, confirm a scope change, supply a value); a long document is linked to its preview in sdlc_ui rather than shown in full.

# Notes

The user's token is checked at the router, and DEC-0010's forwarding stays behind it
([DEC-0017](../../decisions/DEC-0017.md)).

Google documents this flow: Gemini Enterprise obtains an OAuth access token or ID token on behalf of the signed-in user after consent and sends it in the `Authorization` header of calls to a registered A2A agent; an ADK agent on Agent Runtime receives it through the authorization ID named in its registration (the authorization needs the `cloud-platform` scope). The platform registers one A2A agent, the [A2A router](FR-SURF-002.md), for the whole catalog and ad-hoc chat.

To verify: that Gemini Enterprise shows an A2A task in the *input-required* state as a question in the conversation and sends the user's reply, with the user's token, back to the A2A router.

# Citations

[1] [Register and manage A2A agents](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent)
[2] [Register and manage ADK agents hosted on Agent Runtime](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-adk-agent)
