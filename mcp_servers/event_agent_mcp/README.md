# event_agent_mcp

The MCP server for scheduled and event-triggered runs, acting as the **system identity**
([component](../../spec/components/event-agent-mcp.md), [DEC-0007](../../spec/decisions/DEC-0007.md),
[DEC-0015](../../spec/decisions/DEC-0015.md), [DEC-0018](../../spec/decisions/DEC-0018.md)). Only the event agents'
Agent Runtime engine (ci_workflow_agent) calls it. It checks each run against its declared subscription, allows only
the subscription's writes, and acts with the machine users' tokens; no tool merges, approves or pushes to a default
branch.

Cloud Run service; MCP revision 2026-07-28 over streamable HTTP, stateless.

## Architecture

```mermaid
flowchart LR
  CI[ci_workflow_agent engine] -- "MCP /mcp<br/>ID token of event-agents SA<br/>X-SDLC-Team, -Subscription, -Run-Id, -Event-*" --> I
  subgraph event_agent_mcp
    I[Caller: system surface<br/>sdlc_identity] --> R[Run: team in system.yaml,<br/>subscription enabled]
    R --> P[system_policy +<br/>subscription writes]
    P --> T[Tools]
    T --> AU[[Audit]]
  end
  CFG[(Active bundle)] -.-> I & R & P
  T -- "machine user" --> CR[Team control repo<br/>features/ID/links.yaml]
  T -- "machine user" --> TR[Target repos<br/>agentic-sdlc/feature/ID]
  T -- "system Jira account" --> JI[Jira]
  T -- "workspace_run" --> CW[code_workspace job]
  T --> ST[(Artifact bucket<br/>artifacts/system/runs/)]
  CW --> ST
```

- **Caller.** `Authorization: Bearer <Google ID token>` of a service account under `identity.callers` for a surface
  marked `system: true` (`event_agents`), for `PUBLIC_URL`, whatever `identity.mode` is. Only locally, in
  `trusted_header` mode, may it send `X-SDLC-Surface: event_agents` instead. A request that forwards a user is
  refused.
- **Run.** `X-SDLC-Team` (one of `system.yaml`'s teams), `X-SDLC-Subscription` (declared, enabled), `X-SDLC-Run-Id`;
  the event: `X-SDLC-Event-Source`, `-Type`, `-Delivery`, `-Subject`.
- **Policy.** The tools of `system.yaml`'s tool groups; a write tool only when the subscription lists it under
  `writes`. Every list, call and refusal is audited with the event's metadata, never argument values.

## Tools

| Tools | What they do |
|---|---|
| `feature_status`, `control_read_file` | The feature's artifacts and approvals, each target's plan, Jira keys, recorded writes and the team's review settings |
| `repo_list`, `repo_read_file`, `repo_pull_requests` | The team's product repositories (open pull requests with their head commit) |
| `workspace_run` | A change set built and tested in the Code Workspace and pushed to `agentic-sdlc/feature/<id>`, with the lockfiles the repository's lock step regenerates (a change set never writes them, DEC-0027); needs the plan merged into main by a person |
| `implementation_open_pull_request` | `[agentic-sdlc] <feature>` from `agentic-sdlc/feature/<id>` into the target's default branch, with the control ID and Jira keys |
| `pull_request_comment` | On one of the feature's pull requests, to say what blocks the run |
| `pull_request_files`, `pull_request_checks`, `jira_read_issue` | A pull request's changed files, its title, description and CI checks, and the team's Jira issues, for reviews |
| `pull_request_review` | The run's review of its pull request by the machine user, event `COMMENT` only; its structured `findings` are recorded with the feature for a revision to address ([DEC-0021](../../spec/decisions/DEC-0021.md)) |
| `finding_task` | One Jira Task per pull request and analysis for findings at or above the team's severity, recorded first under `records/` |

Each write is recorded in the feature's `features/<id>/links.yaml` on its branch in the control repository.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8081` | Port (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment |
| `CONFIG_SOURCE` | required | Configuration bucket (`gs://...`) or folder |
| `CONFIG_REFRESH_SECONDS` | `30` | How often the active bundle is re-checked |
| `STORE_MOUNT_PATH` | required | Mount of the artifact bucket; Code Workspace requests go under `artifacts/system/runs/` |
| `PUBLIC_URL` | `http://localhost:8081` | Audience of callers' ID tokens |
| `SYSTEM_TOKEN_<PROVIDER>` | - | Machine users' tokens by provider ID: `SYSTEM_TOKEN_GITHUB`, `SYSTEM_TOKEN_JIRA_CLOUD` (Secret Manager) |
| `WORKSPACE_MODE` | - | `job` (the Cloud Run job `WORKSPACE_JOB`), `local` (in process, local only) or empty (none) |
| `WORKSPACE_JOB` | - | `projects/<p>/locations/<r>/jobs/<name>` |
| `WORKSPACE_TIMEOUT_SECONDS` | `1200` | One Code Workspace execution's limit |
| `LOG_LEVEL` | `INFO` | Minimum log level |

What the system identity may do is in `config/env/<env>/system.yaml` and `config/subscriptions.yaml`
([Configuration](../../docs/configuration/README.md)).

## Build and test

```sh
cd mcp_servers/event_agent_mcp && uv run pytest
docker build -f mcp_servers/event_agent_mcp/Dockerfile -t event-agent-mcp .   # from the repository root
```

## Run locally

Unattended runs need Agent Runtime, so locally the tests exercise this server with faked providers. To start it on
its own:

```sh
CONFIG_SOURCE=.data/config STORE_MOUNT_PATH=.data/store WORKSPACE_MODE=local uv run sdlc-event-agent-mcp
```

## Deploy to Google Cloud

Terraform: [infra/gcp/events.tf](../../infra/gcp/events.tf). Runs as `sdlc-dev-event-agent-mcp`; mounts only
`artifacts/system/`; reads `system-pat-github` and `system-pat-jira`; may start the Code Workspace job with overrides
and read its executions (both granted on that job only). Only the event agents' service account may invoke it.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -f mcp_servers/event_agent_mcp/Dockerfile -t $REPO/event-agent-mcp:$TAG . && docker push $REPO/event-agent-mcp:$TAG
# infra/gcp/dev.tfvars: event_agent_mcp_image = "$REPO/event-agent-mcp:$TAG"
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

## Operations

- Audit: `gcloud logging read 'resource.labels.service_name="event-agent-mcp" AND jsonPayload.log_type="sdlc_audit"'`;
  `tool.call` records carry the tool, outcome and run ID.
- `workspace_failed`: read the Code Workspace execution (`gcloud run jobs executions list --job sdlc-dev-code-workspace`)
  and its `result.json` under `artifacts/system/runs/<run>/`.
- A Jira 400 "invalid: project" usually means the system Jira account cannot sign in or cannot see the project:
  check `GET /rest/api/3/myself` with that account and token.
