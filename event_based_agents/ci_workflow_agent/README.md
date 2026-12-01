# ci_workflow_agent

Implements merged features and reviews pull requests, one run per event or request
([component](../../spec/components/ci-workflow-agent.md), [DEC-0015](../../spec/decisions/DEC-0015.md),
[DEC-0018](../../spec/decisions/DEC-0018.md), [DEC-0021](../../spec/decisions/DEC-0021.md)). An ADK graph workflow
on the event agents' own Agent Runtime engine, acting as the system identity and calling tools only through
event_agent_mcp.

## Architecture

```mermaid
flowchart TB
  RUN[event-runner job] -- "create session: team, subscription,<br/>run ID, workflow, inputs, event" --> RT
  subgraph Engine["ci_workflow_agent engine (event-agents SA)"]
    RT[runtime.py<br/>refuses anything else] --> ROOT{workflow in state}
    ROOT -- implement --> IS[status: plan merged?<br/>open PR? findings?]
    IS --> IM[implementer<br/>skill: implementation]
    IM --> IF[finish: open or update PR,<br/>or comment why blocked]
    ROOT -- security_review / quality_review --> RG[gather: PR files, CI checks,<br/>design, plan, stories]
    RG --> RV[reviewer<br/>review-security-code /<br/>review-quality-code]
    RV --> RP[post: COMMENT review,<br/>findings recorded, Jira task]
  end
  IS & IM & IF & RG & RV & RP -- "MCP + X-SDLC-Team/Subscription/Run" --> EM[event_agent_mcp]
  IM -. workspace_run .-> EM
```

- **`implement`** (`ci_implement`: a feature's pull request merged into main, or a request; inputs `control_id`,
  `repo`, and for a revision `feedback` and/or `revision`): the implementer writes the change with tests and builds
  it with `workspace_run` on `agentic-sdlc/feature/<control-id>`; when ready, `implementation_open_pull_request`
  opens it into the target's default branch (a revision updates the open one); when blocked, the reason is
  commented on the feature's pull request.
  - A **revision** reads the latest recorded security and quality findings of its pull request at or above the
    team's `jira_min_severity`, gives them to the implementer as data, and reports each as addressed or not. With no
    feedback and no findings it stops (`nothing_to_revise`).
- **`security_review`, `quality_review`** (`ci_security_review`, `ci_quality_review`: a pull request opened or
  updated, a request, or the follow-on after an implementation): one fresh-context reviewer reviews the pull
  request with its CI checks and, for a feature's pull request, the design, plan and stories; findings on changed
  lines become inline comments; the review is posted comment-only with its findings recorded, and findings at or
  above the team's severity become a Jira Task.

The steps around the model are deterministic: they call event_agent_mcp directly and pass the model only what it
needs (never the event's payload). Reading budgets cap file reads per run.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SDLC_MCP_URL` | `http://127.0.0.1:8081/mcp` | event_agent_mcp |
| `SDLC_MCP_AUDIENCE` | the URL without `/mcp` | Audience of the runtime's ID token |
| `SDLC_CALLER_AUTH` | `id_token` | `none` only against a local event_agent_mcp |
| `SDLC_MCP_TIMEOUT` | `30` | Seconds per MCP call (deploy sets `1300`: a Code Workspace run takes minutes) |
| `SDLC_AGENT_MODEL`, `SDLC_REVIEW_MODEL` | `gemini-3.8-flash`, `gemini-3.5-flash` | Implementing and reviewing models |
| `SDLC_MODEL_LOCATION` | `eu` | Vertex AI location of the models |
| `SDLC_SKILLS_DIR` | packaged, else the repository's `skills/` | Skills |

Which events start which workflow, and what each may write: `config/subscriptions.yaml`
([reference](../../docs/configuration/reference.md#subscriptions)).

## Build and test

```sh
cd event_based_agents/ci_workflow_agent && uv run pytest   # every workflow with a scripted model and a faked MCP server
```

## Run locally

There is no local runtime: the event gateway starts runs on Agent Runtime. The tests run each workflow end to end in
ADK's in-memory runner.

## Deploy to Google Cloud

```sh
uv run python event_based_agents/ci_workflow_agent/deploy.py --env dev --dry-run
uv run python event_based_agents/ci_workflow_agent/deploy.py --env dev       # from a clean checkout
```

It creates or updates the engine `sdlc-ci-workflow-agent-dev`, running as the event agents' service account (the
system identity, declared as the `event_agents` caller), with only the operations the event runner needs
(`async_create_session`, `async_get_session`, `async_stream_query`). The first deployment prints the resource name
for `event_agent_engine` in `infra/gcp/dev.tfvars`. Skills ship inside the engine: a change to `skills/` needs a
redeploy.

## Operations

A run's state and result: the event gateway's record (`events/runs/<run>.json`) and user_agent's `run_status`. Each
tool call is audited by event_agent_mcp with the run ID.
