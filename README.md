# Agentic SDLC v2

A platform that runs pre-defined agentic workflows for the software development lifecycle (SDLC) on behalf of users
and teams. People work with an interactive agent to explore ideas, write features and user stories, design changes
and plan them. Event-based agents then implement and review those changes, and diagnose alerts, deployments and
failed jobs in operation. Every stage ends with an artifact a person approves, and no agent approves or merges its own
work.

**Status:** phases 0 to 5 are done; phase 5 put the event path, implementation and security and quality reviews on
ci_workflow_agent live on the development project. Phase 6 (operations_agent) is deployed to the development
project, with its alerts on; its exit gate is in progress. Phase 7 (evaluation and hardening) is not started. See the
[implementation plan](docs/plans/implementation-plan.md).

## How it works

| Stage | Agent | Output | Approved by |
|---|---|---|---|
| Explore | user_agent | Answers from knowledge search, brainstorm briefs | - |
| Features and stories | user_agent | A feature with its stories, reviewed; committed to the feature's branch and created in Jira as the user | The user, in chat |
| Design | user_agent | A design specification reviewed by seven fresh-context reviewers, committed to the feature's branch | The user, in chat |
| Plan | user_agent | `plan-<repo>.md` per target repository; then one `[agentic-sdlc]` pull request into the control repository's main | A person merges it |
| Implement | ci_workflow_agent | Code and tests built in the Code Workspace; `[agentic-sdlc]` pull request on each target repository | A person merges each |
| Review | ci_workflow_agent | Security and quality reviews (comments only) on every pull request; Jira tasks for findings | Advisory |
| Revise | ci_workflow_agent | A revision addressing the open findings and the user's feedback | A person asks for it |
| Operate | operations_agent | Alert diagnoses, deployment checks and failed-job causes; incident and bug records; their Jira issues | A team member confirms a record in chat and a person merges its pull request on the control repository; only then is the Jira issue created |

The flow follows the
[AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook) (each stage ends with a
committed, approved artifact) and the [Elephant-Goldfish Model](https://egm.dev/) (the drafting agent has the whole
conversation; reviewers read only the written document).

## Architecture at a glance

```mermaid
flowchart LR
  U[Browser] --> UI[sdlc_ui + IAP]
  GE[Gemini Enterprise] --> RT[a2a_router]
  UI & RT --> UA[user_agent<br/>Agent Runtime]
  UI & UA --> UM[user_agent_mcp]
  UM --> KS[knowledge_search]
  UM --> SYS[GitHub · Bitbucket · Jira<br/>as the user]
  UA -- A2A --> GW[event_gateway]
  WH[Webhooks] --> GW
  CM[Cloud Monitoring<br/>alerts, deployments, jobs] --> GW
  GW --> RUN[event-runner job] --> CI[ci_workflow_agent<br/>Agent Runtime]
  RUN --> OPS[operations_agent<br/>Agent Runtime]
  CI & OPS --> EM[event_agent_mcp]
  EM --> CW[code_workspace job]
  EM --> SYS2[GitHub · Jira<br/>as machine users]
  EM --> GCP[Cloud Logging · Monitoring<br/>Run · Trace, read only]
  CFG[(config/<br/>active bundle)] -.-> UM & EM & GW & RT
```

- **Surfaces:** sdlc_ui (Next.js with CopilotKit over AG-UI, behind IAP) and Gemini Enterprise through one A2A
  router.
- **Identity:** Cloud Identity accounts, federated from Microsoft Entra ID. Surfaces forward the user and prove
  themselves with their service account's Google ID token. Unattended runs act as a system identity.
- **Agents:** Python and Google ADK graph workflows on Agent Runtime, with Gemini on Vertex AI. user_agent is
  interactive; ci_workflow_agent and operations_agent run unattended on their own engines as the system identity.
  operations_agent reads logs, metrics, revisions, executions and traces of the services and jobs a team declares,
  and changes none of them.
- **MCP servers:** exactly two. `user_agent_mcp` serves calls made as a user, and `event_agent_mcp` serves
  unattended runs. Both enforce the access declared in `config/`, deny by default, and audit every call.
- **Knowledge:** one ingest pipeline and an internal search service, filtered by what each user may read.
- **Hosting:** Google Cloud, in europe-west3. Locally, Docker Compose.

The full picture is in [docs/architecture.md](docs/architecture.md).

## Documentation

| Read | For |
|---|---|
| [docs/](docs/README.md) | The operating manual: [architecture](docs/architecture.md), [local development](docs/local-development.md), [deploying to Google Cloud](docs/gcp-deployment.md), [environment variables](docs/environment-variables.md) |
| [docs/configuration/](docs/configuration/README.md) | Managing `config/`: the access model, publish and activate, the [attribute reference](docs/configuration/reference.md) and [samples](docs/configuration/samples.md) |
| [spec/](spec/index.md) | The specification, an [Open Knowledge Format 0.3](https://okf.md/) bundle: [components](spec/components/index.md), [requirements](spec/requirements/index.md), [decisions](spec/decisions/index.md), traceability |
| [AGENTS.md](AGENTS.md) | Fixed decisions and working rules for people and coding agents |

## Repository layout

| Path | Component | README |
|---|---|---|
| `sdlc_ui/` | Web UI and its backend | [sdlc_ui](sdlc_ui/README.md) |
| `a2a_router/` | A2A entry point for Gemini Enterprise | [a2a_router](a2a_router/README.md) |
| `interactive_agents/user_agent/` | The interactive agent and its workflows | [user_agent](interactive_agents/user_agent/README.md) |
| `event_based_agents/ci_workflow_agent/` | Implementation and review workflows | [ci_workflow_agent](event_based_agents/ci_workflow_agent/README.md) |
| `event_based_agents/operations_agent/` | Operations | [operations_agent](event_based_agents/operations_agent/README.md) |
| `mcp_servers/user_agent_mcp/` | MCP server for user calls | [user_agent_mcp](mcp_servers/user_agent_mcp/README.md) |
| `mcp_servers/event_agent_mcp/` | MCP server for unattended runs | [event_agent_mcp](mcp_servers/event_agent_mcp/README.md) |
| `event_gateway/` | Webhooks, requests and the event runner | [event_gateway](event_gateway/README.md) |
| `code_workspace/` | Build-and-test job | [code_workspace](code_workspace/README.md) |
| `knowledge_ingest/`, `knowledge_search/` | Knowledge pipeline and search | [ingest](knowledge_ingest/README.md), [search](knowledge_search/README.md) |
| `config/` | The declared access model and `sdlc-config` | [config](config/README.md) |
| `skills/` | SKILL.md instructions for every step | [skills](skills/README.md) |
| `libs/` | Shared Python libraries | [list](docs/architecture.md#components) |
| `infra/` | Terraform for Google Cloud | [infra](infra/README.md) |
| `compose/`, `docker-compose.yml` | The local stack | [local development](docs/local-development.md) |
| `tools/` | The spec bundle tool, the MkDocs hook, Agent Runtime deployment | - |
| `spec/`, `docs/`, `mkdocs.yml` | Specification and documentation site | - |

## Quick start

Requires [uv](https://docs.astral.sh/uv/), Docker, Node.js 24 and the gcloud CLI.

```sh
uv sync --all-packages && (cd sdlc_ui && npm ci)
uv run pytest && (cd sdlc_ui && npm test)                         # everything tests without credentials

cp -r config/env/example config/env/local                          # then set identity mode trusted_header, your user
uv run sdlc-config publish --env local --to .data/config --activate
EMBEDDINGS=hash uv run sdlc-knowledge-ingest --env local --config .data/config --out .data/knowledge --no-extract
docker compose --env-file compose/local.env up --build user-agent-mcp knowledge-search user-agent sdlc-ui
```

Then open <http://localhost:3000>. The details are in [docs/local-development.md](docs/local-development.md). To
deploy, see [docs/gcp-deployment.md](docs/gcp-deployment.md).

## Working with the specification

```sh
uv run python tools/okf_bundle.py build   # regenerate indexes, traceability and the site navigation
uv run python tools/okf_bundle.py lint    # must report 0 problems
uv run mkdocs serve                       # browse the specification and docs locally
uv run mkdocs build --strict              # must build with no warnings
```

Every change starts from the specification. New behaviour is a decision in `spec/decisions/` that a person
accepts, and requirements and component concepts are updated with the code. Conventions are in
[spec/conventions.md](spec/conventions.md).
