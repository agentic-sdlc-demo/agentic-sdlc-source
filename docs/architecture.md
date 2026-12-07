# Architecture

The platform runs pre-defined SDLC workflows for users and teams. People work with an interactive agent
(user_agent) to explore, write features and stories, design and plan; event-based agents run unattended:
ci_workflow_agent implements and reviews, and operations_agent diagnoses alerts, deployments and failed jobs. Every stage ends with an artifact a person approves, and no agent
approves or merges its own work.

This page is the overview. Each component's README has its own detail; the specification's
[component catalogue](../spec/components/index.md) has the requirements each one satisfies.

## The platform

```mermaid
flowchart LR
  subgraph People
    U[User in a browser]
    GE[Gemini Enterprise app]
  end

  subgraph Experience
    UI[sdlc_ui<br/>Cloud Run + IAP]
    RT[a2a_router<br/>Cloud Run, public]
  end

  subgraph Interactive["Interactive agents (Agent Runtime)"]
    UA[user_agent<br/>ADK workflows]
  end

  subgraph UserTools["User calls"]
    UMCP[user_agent_mcp<br/>Cloud Run]
    KS[knowledge_search<br/>Cloud Run, internal]
  end

  subgraph Events["Unattended runs"]
    GW[event_gateway<br/>Cloud Run, public]
    RUN[event-runner<br/>Cloud Run job]
    CI[ci_workflow_agent<br/>Agent Runtime]
    OPS[operations_agent<br/>Agent Runtime]
    EMCP[event_agent_mcp<br/>Cloud Run]
    CW[code_workspace<br/>Cloud Run job]
  end

  subgraph Data["Google Cloud data"]
    CFG[(Configuration bucket)]
    ART[(Artifact bucket)]
    SM[(Secret Manager)]
    KB[(Knowledge bucket)]
  end

  subgraph External["Team systems"]
    GH[GitHub / Bitbucket]
    JI[Jira / Confluence]
  end

  subgraph Ops["Google Cloud operations"]
    CM[Cloud Monitoring<br/>alert policies]
    OBS[Cloud Logging · Monitoring<br/>Cloud Run · Cloud Trace]
  end

  U --> UI
  GE -- "A2A, user's Google token" --> RT
  UI -- "AG-UI stream" --> UA
  RT --> UA
  UI -- "HTTP API as the user" --> UMCP
  UA -- "MCP as the user" --> UMCP
  UMCP --> KS
  UMCP -- "user's own connection" --> GH
  UMCP -- "user's own connection" --> JI
  UA -- "A2A: implement, review" --> GW
  UI -- "simulated events" --> GW
  GH -- "webhooks" --> GW
  CM -- "webhook channel" --> GW
  GW -- "one execution per run" --> RUN
  RUN -- "session + stream" --> CI
  RUN -- "session + stream" --> OPS
  CI -- "MCP as the system identity" --> EMCP
  OPS -- "MCP as the system identity" --> EMCP
  EMCP -- "ops_read, declared services only" --> OBS
  EMCP -- "workspace_run" --> CW
  EMCP -- "machine user" --> GH
  EMCP -- "system Jira account" --> JI
  CW -- "push agentic-sdlc/feature/*" --> GH
  UMCP & EMCP & GW & RT -.-> CFG
  UMCP & EMCP & CW & GW & RT -.-> ART
  UMCP & EMCP & CW & GW -.-> SM
  KS -.-> KB
```

Everything runs in one Google Cloud project per environment, in `europe-west3`; models run on Vertex AI in `eu`.
Locally, Docker Compose runs the same services (see [Local development](local-development.md)).

## Components

| Component | Kind | Folder | Role |
|---|---|---|---|
| sdlc_ui | Cloud Run service (Next.js) | [sdlc_ui/](../sdlc_ui/README.md) | Web UI and its backend: chat, chats, artifacts, connections, simulated events |
| a2a_router | Cloud Run service | [a2a_router/](../a2a_router/README.md) | The one A2A entry point to user_agent, for Gemini Enterprise |
| user_agent | Agent Runtime engine | [interactive_agents/user_agent/](../interactive_agents/user_agent/README.md) | The interactive agent and its SDLC workflows |
| user_agent_mcp | Cloud Run service | [mcp_servers/user_agent_mcp/](../mcp_servers/user_agent_mcp/README.md) | MCP server for calls made as a user; enforces access |
| knowledge_search | Cloud Run service (internal) | [knowledge_search/](../knowledge_search/README.md) | Hybrid and graph search over the knowledge store |
| knowledge_ingest | Cloud Run job (by hand or scheduled) | [knowledge_ingest/](../knowledge_ingest/README.md) | Builds the knowledge store from declared sources and publishes it to the knowledge bucket |
| event_gateway | Cloud Run service + job | [event_gateway/](../event_gateway/README.md) | Webhooks, simulated events and A2A requests in; runs out, through the event runner job |
| ci_workflow_agent | Agent Runtime engine | [event_based_agents/ci_workflow_agent/](../event_based_agents/ci_workflow_agent/README.md) | Implementation, security review and quality review workflows |
| operations_agent | Agent Runtime engine (its own) | [event_based_agents/operations_agent/](../event_based_agents/operations_agent/README.md) | Alert triage, deployment checks, incident and bug records (DEC-0030) |
| event_agent_mcp | Cloud Run service | [mcp_servers/event_agent_mcp/](../mcp_servers/event_agent_mcp/README.md) | MCP server for unattended runs, as the system identity |
| code_workspace | Cloud Run job | [code_workspace/](../code_workspace/README.md) | Applies, builds, tests and pushes a change set |
| config | Python package + YAML | [config/](../config/README.md) | The declared access model and the `sdlc-config` CLI |
| skills | SKILL.md files | [skills/](../skills/README.md) | Instructions for every drafting, implementing and reviewing step |
| infra | Terraform | [infra/](../infra/README.md) | The Google Cloud environment |

Shared Python libraries in [libs/](../libs/) are used by the services above and never deployed alone:

| Library | Used by | Role |
|---|---|---|
| [sdlc_service](../libs/sdlc_service/README.md) | every Python service | `/healthz` and serving on `PORT` |
| [sdlc_logging](../libs/sdlc_logging/README.md) | every Python service | JSON logs and audit records |
| [sdlc_config_store](../libs/sdlc_config_store/README.md) | services, knowledge_ingest, `sdlc-config` | Reading the active configuration bundle |
| [sdlc_identity](../libs/sdlc_identity/README.md) | MCP servers, a2a_router, event_gateway, knowledge_search | Who the user or caller is |
| [sdlc_directory](../libs/sdlc_directory/README.md) | user_agent_mcp, event_gateway, `sdlc-config` | A user's teams, roles and user groups |
| [sdlc_policy](../libs/sdlc_policy/README.md) | MCP servers, `sdlc-config` | Deny-by-default access decisions and rate limits |
| [sdlc_connectors](../libs/sdlc_connectors/README.md) | MCP servers, event_gateway, code_workspace | GitHub, Bitbucket, Jira and Confluence clients |
| [sdlc_control](../libs/sdlc_control/README.md) | MCP servers | The team control repository: branches, approvals, records |
| [sdlc_workspace](../libs/sdlc_workspace/README.md) | event_agent_mcp | Starting the Code Workspace job and reading its result |
| [sdlc_artifacts](../libs/sdlc_artifacts/README.md) | user_agent_mcp (reads); event_agent_mcp (writes, phase 6) | Team artifacts under `artifacts/teams/<team>/` (DEC-0030) |
| [sdlc_knowledge](../libs/sdlc_knowledge/README.md) | knowledge_ingest, knowledge_search | The JSONL store format and embedders |
| [sdlc_adk](../libs/sdlc_adk/README.md) | user_agent, ci_workflow_agent, operations_agent, a2a_router | Shared ADK pieces: MCP calls, workflow steps, the A2A client |

## How work flows

### A feature, from chat to merged code

```mermaid
sequenceDiagram
  autonumber
  actor P as Person
  participant UA as user_agent
  participant UM as user_agent_mcp
  participant CR as sdlc-control repo
  participant J as Jira
  participant GW as event_gateway
  participant CI as ci_workflow_agent
  participant EM as event_agent_mcp
  participant T as Target repo

  P->>UA: idea, ticket or bug
  UA->>UA: brainstorm, draft feature + stories, fresh-context reviews
  P->>UA: approve in chat
  UA->>UM: feature_open, jira_create_feature
  UM->>CR: branch agentic-sdlc/feature/ID: feature.md
  UM->>J: Feature + Stories (as the user)
  UA->>UA: design, reviewed, P approves
  UA->>UM: control_publish (design.md)
  UA->>UA: plan per target repo, P approves each
  UA->>UM: plan_publish (plan-REPO.md), feature_finalize
  UM->>CR: PR "[agentic-sdlc] FEATURE" into main
  P->>CR: a person merges the PR
  UA->>GW: A2A request: implement (merged PR)
  GW->>CI: one run per target repo (event-runner job)
  CI->>EM: feature_status, repo reads, workspace_run
  EM->>T: push agentic-sdlc/feature/ID, open PR
  GW->>CI: follow-on security + quality reviews
  CI->>EM: pull_request_review (COMMENT only), finding_task
  EM->>J: Jira Task for findings at the team's severity
  P->>UA: revise (feedback and/or open findings)
  P->>T: a person reviews and merges
```

- Artifacts approved in chat are committed to the feature's branch on the team's **control repository**; only the
  feature's pull request, merged by a person, approves them for implementation
  ([DEC-0018](../spec/decisions/DEC-0018.md)).
- Runs are named by their facts (pull request, commit, subscription, inputs), so a webhook, a simulation and a
  request for the same facts start one run.
- Every pull request an agent opens is titled `[agentic-sdlc] <feature>` from `agentic-sdlc/feature/<control-id>`.

### An unattended run

```mermaid
sequenceDiagram
  participant S as Webhook / sdlc_ui / user_agent
  participant GW as event_gateway
  participant B as Artifact bucket (events/)
  participant J as event-runner job
  participant AR as ci_workflow_agent engine
  S->>GW: delivery, simulation or A2A request
  GW->>GW: verify, triage against subscriptions.yaml
  GW->>B: claim run (events/claims/), active entry, job file
  GW->>J: jobs:run with RUN_JOB=jobs/RUN.json
  GW-->>S: 202 / A2A task
  J->>AR: create session (team, subscription, run, inputs)
  J->>AR: stream the run to its end
  J->>B: run record (events/runs/), end active entry
  J->>GW: follow-on reviews after an implementation
```

At most `MAX_RUNS_PER_TEAM` runs of one team are in progress; a failed run exits non-zero and the job retries it
([DEC-0019](../spec/decisions/DEC-0019.md)). The event runner starts each run on its agent's engine (`AGENT_URLS`):
ci_workflow_agent for pull requests and requests, operations_agent for Google Cloud events.

### An alert, from incident to Jira

```mermaid
sequenceDiagram
  autonumber
  participant CM as Cloud Monitoring
  participant GW as event_gateway
  participant OPS as operations_agent
  participant EM as event_agent_mcp
  participant TA as Team artifacts
  actor P as Team member
  participant UA as user_agent
  participant CR as sdlc-control repo
  participant J as Jira

  CM->>GW: incident opened (policy labels sdlc_event, sdlc_action)
  GW->>GW: team whose systems.google_cloud declares the service or job
  GW->>OPS: run (event-runner job): alert_triage, deployment_check, deployment_failed or job_failure
  OPS->>EM: ops_read: metrics, logs, revisions or executions, traces
  OPS->>OPS: analyst (skill ops-*) diagnoses within a budget
  OPS->>EM: incident_record, commit_comment on a deployed commit
  EM->>TA: one record per fingerprint (artifacts/teams/TEAM/)
  P->>UA: confirm the record in chat (confirm_record)
  UA->>CR: pull request with incidents/FP.md or bugs/FP.md, as the user
  P->>CR: a person merges it
  CR->>GW: merged pull request (webhook) or request_record_issue
  GW->>OPS: incident_confirm
  OPS->>EM: incident_jira
  EM->>J: the record's one issue (system account)
  CM->>GW: incident closed
  GW->>OPS: alert_closed: summary on the record and its issue
```

- operations_agent changes no service: it reads, diagnoses and reports
  ([DEC-0030](../spec/decisions/DEC-0030.md)). A repeated alert adds an occurrence to its record.
- No Jira issue is written until a person has confirmed the record and merged its pull request.

## Identity and access

```mermaid
flowchart TB
  subgraph Users
    B[Browser] -- IAP --> UI[sdlc_ui]
    G[Gemini Enterprise] -- "Google token (OAuth client)" --> R[a2a_router]
  end
  UI -- "ID token of sdlc_ui SA + X-SDLC-User-*" --> M[user_agent_mcp]
  UI -- "access token" --> E[user_agent engine]
  R -- "access token; user in session state" --> E
  E -- "ID token of interactive-agents SA + X-SDLC-User-*" --> M
  E -- "ID token + user" --> GW[event_gateway /a2a]
  GW -- "access token (gateway SA)" --> C[ci_workflow_agent engine]
  GW -- "access token (gateway SA)" --> O[operations_agent engine]
  C -- "ID token of event-agents SA + X-SDLC-Team/Subscription/Run" --> EM[event_agent_mcp]
  O -- "ID token of event-agents SA + X-SDLC-Team/Subscription/Run" --> EM
  M -- "policy from config/" --> P{{Access Policy}}
  EM -- "system_policy + subscription writes" --> P
```

- **Calls are made as the user.** Surfaces forward the user (`X-SDLC-User-Id`, `X-SDLC-User-Email`) and prove
  themselves with their service account's Google ID token; the MCP server accepts only callers declared under
  `identity.callers` ([DEC-0010](../spec/decisions/DEC-0010.md)).
- **Access is declared, not coded.** Tool groups, surfaces, teams, user groups and grants live in
  [config/](configuration/README.md). The MCP servers decide, deny by default, and audit every list, call and
  refusal. A team run keeps only what its team or everyone is given.
- **Unattended runs act as the system identity**, the event agents' service account, with only the tool groups in
  `system.yaml` and only the writes their subscription lists. Writes go through machine users (`machine_users`),
  whose merges never approve.
- **Secrets** are Secret Manager secrets delivered as environment variables; users' own connection secrets are
  encrypted by user_agent_mcp under `secrets/users/<id>/`. No tool accepts or returns a secret.

## Storage

| Store | Contents | Written by |
|---|---|---|
| Configuration bucket `<project>-<prefix>-config` | Published bundles `bundles/<version>.json` (immutable), `active.json` (the active version), `activations/<time>.json` (who activated what) | `sdlc-config publish`, `activate` |
| Artifact bucket `<project>-<prefix>-artifacts` | `artifacts/users/<id>/` (users' artifacts), `secrets/users/<id>/` (encrypted connections), `artifacts/system/runs/` (Code Workspace requests and results), `artifacts/teams/<team>/` (incident and bug records, read by the team's members), `events/` (deliveries, claims, jobs, runs, active, A2A tasks), `a2a/` (router tasks) | user_agent_mcp, event_agent_mcp, code_workspace, event_gateway, a2a_router |
| Knowledge bucket `<project>-<prefix>-knowledge` | Published knowledge stores `stores/<id>/` (the newest three), `current.json` (the one Knowledge Search serves) | knowledge_ingest (job) |
| Secret Manager `<prefix>-*` | Encryption key, OAuth client, webhook secrets, machine users' tokens | People, by hand |
| Agent Runtime sessions | Chats (user_agent) and runs (ci_workflow_agent, operations_agent) | The engines |
| Team control repository | `features/<control-id>/` feature, design, plans, `links.yaml`; `records/`; `incidents/` and `bugs/` (confirmed records) | user_agent_mcp (as the user), event_agent_mcp (machine user) |

`artifacts/`, `events/` and `a2a/` are deleted after `artifact_retention_days` (7), and team artifacts after
`team_artifact_retention_days` (30). Each MCP server reaches only its own prefixes through IAM conditions.

## Observability

Every Python service writes one JSON object per line on stdout (Cloud Logging reads `severity` and `message`).
Audit records carry `log_type: sdlc_audit` and never tool argument values or tokens:

```sh
gcloud logging read 'jsonPayload.log_type="sdlc_audit"' --project <project> --freshness 1h
```

Agent Runtime engines export traces to Cloud Trace. Each component's README lists its audit events.

## Decisions

The fixed decisions are in [AGENTS.md](../AGENTS.md); the full record is in [spec/decisions](../spec/decisions/index.md).
