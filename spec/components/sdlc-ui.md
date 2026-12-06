---
type: Component
title: sdlc_ui
description: The custom web UI and its backend-for-frontend, built and deployed as one container, where users and teams start workflows, follow runs, answer human tasks and open artifacts.
tags: [component, experience]
status: draft
x-layer: experience
x-folder: sdlc_ui/
x-depends-on: [/components/identity, /components/workflow-engine, /components/human-tasks, /components/artifact-store, /components/connectors, /components/workflow-catalog, /components/user-agent-mcp]
x-satisfies: [/requirements/functional/FR-SURF-001, /requirements/functional/FR-SURF-004, /requirements/functional/FR-IDN-001, /requirements/functional/FR-TEAM-002, /requirements/functional/FR-TEAM-003, /requirements/functional/FR-TEAM-004, /requirements/functional/FR-WFL-003, /requirements/functional/FR-WFL-008, /requirements/functional/FR-CONN-001, /requirements/non-functional/NFR-HOST-001, /requirements/non-functional/NFR-ARCH-001, /requirements/non-functional/NFR-ARCH-002, /requirements/non-functional/NFR-ARCH-003, /requirements/non-functional/NFR-SEC-001, /requirements/non-functional/NFR-SEC-003, /requirements/non-functional/NFR-SEC-007, /requirements/non-functional/NFR-REL-001, /requirements/non-functional/NFR-PERF-001, /requirements/non-functional/NFR-OPS-001, /requirements/non-functional/NFR-OPS-002, /requirements/functional/FR-WFL-009, /requirements/functional/FR-AGT-005, /requirements/functional/FR-TRIG-006]
---

# Purpose

The platform's own surface. One stack: the browser UI and the backend-for-frontend (BFF) that
serves it live in the same container, on the same origin. It shows each user only what they are
entitled to and makes no access decision itself.

# Responsibilities

UI:

- Workflow launcher: list the workflows the user may start, for themselves or a team, and collect inputs.
- Run view: step-by-step progress of each node and its output when the node finishes, cancel and retry.
- Run history: the user's own runs, from every surface; team visibility is considered later.
- Inbox: human tasks (approvals, reviews, missing inputs) of the user's own runs.
- Artifacts: browse, preview and download what runs produced. The user may comment on a selection or lines of an
  artifact and attach one artifact to a new chat before it starts (not to a running one); the chat's first message
  carries the artifact's name and all its comments to user_agent, which reads the artifact itself with
  `artifact_read`. Comments wait in the browser until then and are cleared from it once sent. The artifact picker
  links each artifact to its comments (`/artifacts?artifact=<name>&comments=1`). The team artifacts of the user's
  teams ([DEC-0030](../decisions/DEC-0030.md)) are listed with a team badge and a filter (all, mine, one team),
  opened and commented on like the user's own and attached to a chat with their team (`?artifact=<team>/<name>`);
  they have no delete.
- Chat: a workspace with the user's chats (searchable, starred), starter prompts for the chosen team scope, a
  summary of the user's connections, and a light or dark theme. A starter is offered only when the user's effective
  access in that scope has every tool its workflow starts from; while the access is unknown, none is. A chat
  started here is named after what the user typed, not the prompt composed around it (a starter, an attached
  artifact and its comments).
- Connections: let a user link and revoke their own accounts on downstream systems.
- Team context: choose which of the user's teams a run is for.
- Chats started on another surface (Gemini Enterprise, through the A2A router) appear in the chat list with that
  surface's name and can be continued here ([DEC-0017](../decisions/DEC-0017.md)).
- Events: where the environment allows it, send a simulated event for one of the user's teams' subscriptions to the
  event gateway ([FR-TRIG-006](../requirements/functional/FR-TRIG-006.md), [DEC-0016](../decisions/DEC-0016.md)).

BFF:

- Sign the user in behind Identity-Aware Proxy and verify the signed IAP assertion (`x-goog-iap-jwt-assertion`: signature, issuer, audience) on every request. For now ([DEC-0010](../decisions/DEC-0010.md)) take the user's account ID and email from it, never from IAP's unsigned headers, and forward them as `X-SDLC-User-Id` and `X-SDLC-User-Email` to the agent runtime and user_agent_mcp, calling with the BFF's service account ID token. Never forward the assertion. The internal OAuth app of [DEC-0001](../decisions/DEC-0001.md) and [DEC-0009](../decisions/DEC-0009.md) is suspended until another surface needs user tokens.
- Forward the user's identity on every backend call; never call a backend with a service credential on the user's behalf.
- Shape backend APIs for the UI and relay the run event stream to the browser.
- Serve the UI's static assets, so the browser talks to one origin only. Fonts are part of the build (no font
  service at build or run time).
- Send nothing to third parties: CopilotKit's usage telemetry is off in every environment, in the server and so in
  the browser.

# Out of scope

- Authorization: the [Access Policy](access-policy.md) decides, enforced by the services that own each resource.
- Administering configuration: that is declared in the [Configuration Registry](configuration-registry.md).

# Interfaces

- Provides: the web UI and the BFF API under one hostname.
- Consumes: the [Workflow Catalog](workflow-catalog.md) list, the run API and event stream of the [Workflow Engine](workflow-engine.md), task APIs of [Human Tasks](human-tasks.md), and the artifact and connection API of [user_agent_mcp](user-agent-mcp.md).

# Depends on

- [Identity](identity.md)
- [Workflow Catalog](workflow-catalog.md)
- [Workflow Engine](workflow-engine.md)
- [Human Tasks](human-tasks.md)
- [Artifact Store](artifact-store.md)
- [Connectors](connectors.md)
- [user_agent_mcp](user-agent-mcp.md)

# Owns

- User sessions. Nothing else durable beyond what the browser keeps for one user, under keys scoped by the user's
  account ID: the theme, starred chats, and artifact comments not yet sent in a chat. None of it reaches a backend except in a message the user sends.

# Requirements

- [FR-SURF-001: Custom UI](../requirements/functional/FR-SURF-001.md)
- [FR-SURF-004: Same behaviour on every surface](../requirements/functional/FR-SURF-004.md)
- [FR-IDN-001: Sign-in with Cloud Identity, federated from Entra ID](../requirements/functional/FR-IDN-001.md)
- [FR-TEAM-002: Team context](../requirements/functional/FR-TEAM-002.md)
- [FR-TEAM-003: Team runs visible to the team](../requirements/functional/FR-TEAM-003.md)
- [FR-TEAM-004: Many teams per user](../requirements/functional/FR-TEAM-004.md)
- [FR-WFL-003: Start a run](../requirements/functional/FR-WFL-003.md)
- [FR-WFL-008: Run events and history](../requirements/functional/FR-WFL-008.md)
- [FR-CONN-001: Per-user connections](../requirements/functional/FR-CONN-001.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [NFR-ARCH-001: sdlc_ui is one container](../requirements/non-functional/NFR-ARCH-001.md)
- [NFR-ARCH-002: Hostnames and service URLs are configuration](../requirements/non-functional/NFR-ARCH-002.md)
- [NFR-ARCH-003: Self-contained components](../requirements/non-functional/NFR-ARCH-003.md)
- [NFR-SEC-001: Authorization only in the platform's services](../requirements/non-functional/NFR-SEC-001.md)
- [NFR-SEC-003: Tokens stay server side](../requirements/non-functional/NFR-SEC-003.md)
- [NFR-SEC-007: sdlc_ui behind Identity-Aware Proxy](../requirements/non-functional/NFR-SEC-007.md)
- [NFR-REL-001: 99.5% availability](../requirements/non-functional/NFR-REL-001.md)
- [NFR-PERF-001: Application response under 5 seconds on average](../requirements/non-functional/NFR-PERF-001.md)
- [NFR-OPS-001: Reproducible images](../requirements/non-functional/NFR-OPS-001.md)
- [NFR-OPS-002: Local Docker Compose environment](../requirements/non-functional/NFR-OPS-002.md)
- [FR-WFL-009: Resume after signing in again](../requirements/functional/FR-WFL-009.md)
- [FR-AGT-005: Ad-hoc knowledge search and brainstorm chat](../requirements/functional/FR-AGT-005.md)
- [FR-TRIG-006: Simulated events](../requirements/functional/FR-TRIG-006.md)

# Realisation

- One container image named `sdlc_ui`, holding both the UI build and the BFF.
- Deployed as one Cloud Run service in europe-west3, with Identity-Aware Proxy enabled on the service ([DEC-0001](../decisions/DEC-0001.md), accepted). Cloud Run service names allow only lowercase letters, digits
  and hyphens, so the service is `sdlc-ui`.
- Folder `sdlc_ui/`, self-contained; dependency URLs (user_agent_mcp, the ADK application) from environment variables; runs in the local Docker Compose environment.
- CopilotKit for the UI and BFF, with an AG-UI event stream from the agents.
- No admin view (effective-permission explorer) in the first release.
- Built (phase 3): the BFF verifies the IAP assertion on every request (locally, a fixed user), starts each
  chat as a runtime session for the verified user, streams answers through CopilotKit's runtime as AG-UI and
  replays a chat's history from the runtime for the same user; it stores nothing. Artifacts and connections
  pages use user_agent_mcp's HTTP API. Deployed as `sdlc-ui` with IAP on the service (`infra/gcp/sdlc_ui.tf`),
  IAP's service agent the only invoker.
- Built (phase 4a milestone 4): team chats and workflow questions.
  - "New chat" for one of the user's teams (checked against user_agent_mcp's `/api/me`) creates the runtime
    session with `sdlc_team` set, so the run starts in that team's scope; such chats are listed with their team
    and offer the workflows as suggestions ([FR-KNOW-004](../requirements/functional/FR-KNOW-004.md)).
  - Each workflow question (`adk_request_input`) is rendered in the chat with CopilotKit's human-in-the-loop
    hook: review findings with checkboxes (blockers and majors chosen) and a note, a team switch as yes or no,
    and the wait for a merge with a link to the pull request ([FR-HUM-001](../requirements/functional/FR-HUM-001.md),
    [FR-SDLC-004](../requirements/functional/FR-SDLC-004.md)). The BFF sends the answer to the runtime as the
    function response that resumes the workflow, and only for a question the same chat asked; a reopened chat
    shows its questions and answers, and an unanswered one can still be answered.
  - Only the root agent's messages are shown as chat: the drafts and reviewers' JSON of a workflow's own agents
    stay out of it.
- Connections: each provider's form asks for what it signs in with (an Atlassian email for Jira Cloud, the server
  URL for Data Center editions, a username only for a Bitbucket app password), saving checks the token first and
  says as whom, and each saved connection has a Test button.
- Tool calls show as concise cards: what was done, its main argument and how it went; knowledge searches and graph
  queries keep their results (path, source, lines, score; nodes and links) in a collapsed section to inspect;
  workflows show their outcome. Each assistant message shows its time after the user's message, and a turn's last
  one the total; timing is measured in the browser while the chat is open (a reopened chat shows none).
- Tool cards summarise each call from its result: knowledge (question, hits, sources), Jira (keys, summaries,
  statuses, links), repositories (path, lines, entries), artifacts (name, version, size, a preview), the control
  repository (approval, who merged), errors in plain words. A running workflow's card shows its stage, which the BFF
  derives from the workflow's own agents (hidden from the chat) and sends as the agent's state.
- The feature approval card ([DEC-0013](../decisions/DEC-0013.md)): the feature with its size, its stories with their
  points, and the epic to choose (an open one or the proposed one); Approve or Not yet.
- Phase 5b ([DEC-0018](../decisions/DEC-0018.md)): an approval card (`artifact_approval`) for a design or a plan to
  commit; tool cards for the commits and the feature's pull request; cards for requested runs and their results
  (pull requests, reviews with their findings by severity, Jira tasks).
- Phase 6 milestone 4 ([DEC-0030](../decisions/DEC-0030.md)): a confirmation card (`record_confirmation`) for an incident or bug record, with its
  preview: Confirm and open a pull request, or Not now.
- Knowledge cards ([DEC-0022](../decisions/DEC-0022.md)): `knowledge_read` (file, lines, a preview and a link to the original),
  `knowledge_sources` (the readable sources with status and tags), `load_skill`, and the graph card's `hint` when
  nothing matched; the design hand-off card shows the knowledge tags recorded with the feature.
