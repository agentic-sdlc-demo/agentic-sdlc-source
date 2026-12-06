# user_agent

The interactive agent ([user_agent](../../spec/components/user-agent.md),
[Agent Runtime](../../spec/components/agent-runtime.md); FR-AGT-005, FR-SDLC-002 to FR-SDLC-006,
[DEC-0010](../../spec/decisions/DEC-0010.md), [DEC-0018](../../spec/decisions/DEC-0018.md)). It searches knowledge
and brainstorms with the signed-in user, and runs the SDLC workflows from a feature to an approved plan; it then asks
ci_workflow_agent, over A2A, to implement and review. An ADK agent with graph workflows on Agent Runtime; Gemini on
Vertex AI.

Every tool is a user_agent_mcp tool, listed and allowed for this user and surface by user_agent_mcp. The agent holds
no credential beyond proving it is the runtime.

## Architecture

```mermaid
flowchart LR
  UI[sdlc_ui] -- "create session (user, email)<br/>stream query" --> R
  RT[a2a_router] -- "create session (user, email, surface)<br/>stream query" --> R
  subgraph Engine["user_agent engine (interactive-agents SA)"]
    R[runtime.py<br/>same-user sessions only] --> A[Chat agent<br/>knowledge + brainstorm]
    A --> W[Workflows]
    W --> D[Drafter<br/>SDLC_AGENT_MODEL]
    W --> V[Fresh-context reviewers<br/>SDLC_REVIEW_MODEL]
    W --> Q[[Questions to the user<br/>adk_request_input]]
  end
  A & W -- "MCP: ID token + X-SDLC-User-*,<br/>X-SDLC-Team in a team run" --> M[user_agent_mcp]
  W -- "A2A: implement, revise, review<br/>ID token + user" --> GW[event_gateway]
  D & V -.-> G[(Gemini, eu)]
```

| Workflow | What it does |
|---|---|
| `features_and_stories` | Drafts a feature and its stories from a brief, reviews it with fresh-context reviewers, returns it to save |
| `publish_feature` | On approval in chat: opens `agentic-sdlc/feature/<control-id>` on the team's control repository and creates the Jira feature and stories as the user |
| `design_specification` | Drafts a design from the feature, reviewed by seven fresh-context reviewers |
| `hand_off_design` | On approval: commits the design to the feature's branch and links it to the Jira feature |
| `implementation_plan` | Drafts `plan-<repo>.md` for one target repository from the design and the code, reviewed |
| `hand_off_plan` | On approval: commits the plan to the feature's branch |
| `finalize_feature` | When the plan is final: opens `[agentic-sdlc] <feature>` into main; after a person merges it, requests the implementation |
| `request_implementation` | Asks ci_workflow_agent to implement each target repository's plan (A2A to the event gateway) |
| `revise_implementation` | Asks for a revision of an open implementation pull request: the open review findings, and the user's feedback if any ([DEC-0021](../../spec/decisions/DEC-0021.md)) |
| `request_reviews` | Asks for the security and quality reviews of an open pull request |
| `run_status` | Reports the runs requested in this chat: state, pull requests, reviews, findings, Jira tasks |
| `confirm_record` | Shows an incident or bug record of the team (a team artifact), and on the user's confirmation opens its pull request on the control repository as the user ([DEC-0030](../../spec/decisions/DEC-0030.md)) |
| `request_record_issue` | Once the record's pull request is merged, asks operations_agent for its Jira issue (A2A `confirm` to the event gateway) |

Approvals are questions to the user (`adk_request_input`) that sdlc_ui renders as cards and the A2A router turns
into `input-required`; a workflow resumes only on the answer to its own question.

Code: `agent.py` (the agent and its instruction), `workflows.py`, `implementation.py`, `runs.py` (the workflows),
`identity.py` (headers and ID tokens), `runtime.py` (the Agent Runtime application), `app.py` / `__main__.py` (the
local server), `deploy.py` (deployment).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SDLC_MCP_URL` | `http://127.0.0.1:8080/mcp` | user_agent_mcp's MCP endpoint |
| `SDLC_MCP_AUDIENCE` | `SDLC_MCP_URL` | Audience of the runtime's ID token (user_agent_mcp's `PUBLIC_URL`) |
| `SDLC_CALLER_AUTH` | `id_token` | `none`: no ID token, for a local user_agent_mcp in `trusted_header` mode |
| `SDLC_MCP_TIMEOUT` | `30` | Seconds per MCP call (deploy sets `60`) |
| `SDLC_EVENTS_URL`, `SDLC_EVENTS_AUDIENCE` | - | The event gateway, for implementation and review requests; unset: those workflows answer `unavailable` |
| `SDLC_AGENT_MODEL` | `gemini-3.8-flash` | Chat, drafting and revising |
| `SDLC_REVIEW_MODEL` | `gemini-3.5-flash` | The fresh-context reviewers |
| `SDLC_MODEL_LOCATION` | `eu` | Vertex AI location of the models |
| `SDLC_SKILLS_DIR` | packaged | Skills folder override |
| `GOOGLE_CLOUD_PROJECT` | set by Agent Runtime | Vertex AI project |
| `PORT` | `8085` | Local server only |

## Build and test

```sh
cd interactive_agents/user_agent && uv run pytest   # workflows end to end with a scripted model and a faked MCP server
```

## Run locally

The same operations as Agent Runtime, served at `http://localhost:8085/v1/local` (sdlc_ui's local `SDLC_AGENT_URL`):

```sh
gcloud auth application-default login
docker compose --env-file compose/local.env up --build user-agent-mcp user-agent sdlc-ui
# or: SDLC_MCP_URL=http://127.0.0.1:8080/mcp SDLC_CALLER_AUTH=none GOOGLE_CLOUD_PROJECT=<project> uv run python -m user_agent
```

## Self-contained build

[tools/stage_build.py](../../tools/stage_build.py) stages this folder's image as a folder that builds without the
repository. The folder is laid out as the image's `/`:
- `app/` holds the package and its workspace libraries as plain source (no wheels), `skills/`, and `agent_app.py`,
  which calls `main()`.
- `pyproject.toml` lists the third-party dependencies, pinned from `uv.lock`.

Its Dockerfile copies the folder to `/`, installs those dependencies from the build argument `PYTHON_INDEX_URL`
(default PyPI) and runs `python /app/agent_app.py`. In Google Cloud the agent runs on Agent Runtime (below).

```sh
uv run python tools/stage_build.py interactive_agents/user_agent    # → .build/agentic-sdlc-<commit>/user_agent
docker build -t sdlc-user-agent [--build-arg PYTHON_INDEX_URL=<index>] .build/agentic-sdlc-<commit>/user_agent
docker run -p 8085:8085 -v ~/.config/gcloud:/gcloud:ro \
  -e GOOGLE_APPLICATION_CREDENTIALS=/gcloud/application_default_credentials.json \
  -e GOOGLE_CLOUD_PROJECT=<project> -e SDLC_MCP_URL=<user_agent_mcp>/mcp -e SDLC_CALLER_AUTH=none sdlc-user-agent
```

The server needs Application Default Credentials at startup, and it runs in the local environment only.

## Deploy to Google Cloud

[deploy.py](deploy.py) stages the package with its libraries and the skills under `.build/agent_runtime/` and creates
or updates the engine `sdlc-user-agent-<env>`, running as the interactive agents' service account (declared as the
`user_agent` caller in `identity.yaml`). Project, service account, user_agent_mcp's URL and the event gateway's URL
come from `terraform output`.

```sh
uv run python interactive_agents/user_agent/deploy.py --env dev --dry-run   # stage and print only
uv run python interactive_agents/user_agent/deploy.py --env dev             # from a clean checkout
```

Flags: `--project`, `--service-account`, `--mcp-url`, `--events-url`, `--model`, `--review-model`,
`--model-location`. It refuses uncommitted changes (the engine is labelled with its commit); deploy from a clean
worktree if other work is in progress ([Deploying](../../docs/gcp-deployment.md#6-agent-runtime-engines)). The first
deployment prints the engine's resource name for `agent_engine` in `infra/gcp/dev.tfvars` (used by sdlc_ui and the
A2A router). A change to `skills/` needs a redeploy.

## Operations

Sessions are Agent Runtime sessions of the user; sdlc_ui lists them as chats. The list asks Agent Runtime for
`orderBy=create_time desc` and reads every page (`user_agent.sessions`), since Google's documentation advises against
`update_time desc`, which can answer 503; sdlc_ui sorts the chats by their last update itself. Every tool call is audited by
user_agent_mcp with the session's user; traces go to Cloud Trace.
