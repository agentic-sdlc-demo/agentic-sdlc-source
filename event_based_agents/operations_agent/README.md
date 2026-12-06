# operations_agent

Diagnoses alerts, checks deployments and finds the likely cause of failed rollouts and job executions, one run per
event ([component](../../spec/components/operations-agent.md), [DEC-0030](../../spec/decisions/DEC-0030.md)). An ADK
graph workflow on its own Agent Runtime engine, acting as the system identity and calling tools only through
event_agent_mcp. It changes no service: it reads, diagnoses and reports.

## Architecture

```mermaid
flowchart TB
  RUN[event-runner job] -- "create session: team, subscription,<br/>run ID, workflow, inputs, event" --> RT
  subgraph Engine["operations_agent engine (event-agents SA)"]
    RT[runtime.py<br/>refuses anything else] --> ROOT{workflow in state}
    ROOT -- "alert_triage, alert_closed,<br/>deployment_check, deployment_failed,<br/>job_failure" --> G[gather: metrics, logs,<br/>revisions or executions]
    G --> A[analyst<br/>skill: ops-*<br/>ops_read within a budget]
    A --> W[act: incident_record,<br/>commit_comment,<br/>Jira comment if confirmed]
    ROOT -- incident_confirm --> C[incident_jira:<br/>the record's one issue]
  end
  G & A & W & C -- "MCP + X-SDLC-Team/Subscription/Run" --> EM[event_agent_mcp]
```

| Workflow | Subscription (event) | What it writes |
|---|---|---|
| `alert_triage` | `ops_alert_triage` (alert opened) | The incident record; a comment on its Jira issue once confirmed |
| `alert_closed` | `ops_alert_closed` (alert closed) | The post-incident summary on the record, and on its Jira issue |
| `deployment_check` | `ops_deployment_check` (revision ready, after `delay_minutes`) | The outcome and a before/after table on the revision's commit and pull request; a bug record when `degraded` or `failed` |
| `deployment_failed` | `ops_deployment_failed` (revision not ready) | A bug record; the cause on the revision's commit |
| `job_failure` | `ops_job_failure` (execution failed) | A bug record |
| `incident_confirm` | `ops_confirm` (a record's pull request merged on the control repository, or a request) | The record's one Jira issue; no model step |

Records are team artifacts (`artifacts/teams/<team>/<fingerprint>/`), one per fingerprint: a repeated alert adds an
occurrence. A team member confirms one in chat (user_agent's `confirm_record`), a person merges its pull request, and
only then does `incident_confirm` create the Jira issue.

The steps around the model are deterministic: they call event_agent_mcp directly and give the analyst only what it
needs (never the event's payload). The analyst's JSON is data: only its declared fields are kept, links must be
`https`, and a missing answer still leaves a record with a title of the workflow's own.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SDLC_MCP_URL` | `http://127.0.0.1:8081/mcp` | event_agent_mcp |
| `SDLC_MCP_AUDIENCE` | the URL without `/mcp` | Audience of the runtime's ID token |
| `SDLC_CALLER_AUTH` | `id_token` | `none` only against a local event_agent_mcp |
| `SDLC_MCP_TIMEOUT` | `60` | Seconds per MCP call (deploy sets `120`) |
| `SDLC_AGENT_MODEL` | `gemini-3.8-flash` | The analysts' model |
| `SDLC_MODEL_LOCATION` | `eu` | Vertex AI location of the model |
| `SDLC_SKILLS_DIR` | packaged, else the repository's `skills/` | Skills |
| `LOG_LEVEL` | `INFO` | Minimum log level of `main()` |

Which events start which workflow, and what each may write: `config/subscriptions.yaml`
([reference](../../docs/configuration/reference.md#subscriptions)). The service or job must be declared in the
team's `systems.google_cloud`.

## Build and test

```sh
cd event_based_agents/operations_agent && uv run pytest   # every workflow with a scripted model and a faked MCP server
```

## Run locally

There is no local runtime: the event gateway starts runs on Agent Runtime. The tests run each workflow end to end in
ADK's in-memory runner.

## Deploy to Google Cloud

```sh
uv run python event_based_agents/operations_agent/deploy.py --env dev --dry-run
uv run python event_based_agents/operations_agent/deploy.py --env dev       # from a clean checkout
```

It creates or updates the engine `sdlc-operations-agent-dev`, running as the event agents' service account (the
system identity, declared as the `event_agents` caller), with only the operations the event runner needs. It prints
the resource name for `operations_agent_engine`, which the event gateway reaches through `AGENT_URLS`. Skills ship
inside the engine: a change to `skills/` needs a redeploy. Its infrastructure (event_agent_mcp's read roles, the
alert policies and their webhook channel) is in `infra/gcp/operations.tf`
([deployment](../../docs/gcp-deployment.md), steps h and i).

## Operations

A run's state and result: the event gateway's record (`events/runs/<run>.json`) and user_agent's `run_status`. Each
tool call is audited by event_agent_mcp with the run ID.
