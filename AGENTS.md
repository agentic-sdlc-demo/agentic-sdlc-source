# Agentic SDLC v2

A platform that runs pre-defined agentic workflows for SDLC processes on behalf of users and teams.

## Specification

`spec/` is the system specification, an [Open Knowledge Format 0.3](https://okf.md/spec/) bundle.
Conventions: [spec/conventions.md](spec/conventions.md). Start at [spec/index.md](spec/index.md).

- Components: [spec/components/index.md](spec/components/index.md), one concept per logical component.
- Requirements: [spec/requirements/index.md](spec/requirements/index.md), `FR-*` and `NFR-*`, traced from
  components through `x-satisfies`. Before changing a component, read it and the requirements it links.
- Decisions: [spec/decisions/](spec/decisions/index.md). Only the user moves a decision out of `proposed`.

### Fixed decisions

**Surfaces and identity**
- Surfaces: sdlc_ui (UI and BFF in one container image; CopilotKit with an AG-UI stream; no admin view in the
  first release) and the Gemini Enterprise app, which reaches user_agent through one A2A router (a small Cloud
  Run service, `a2a_router/`). Third-party A2A surfaces such as Microsoft Copilot use the same router later.
  Direct MCP access from coding harnesses is parked.
- Identity: Cloud Identity Google accounts federated from Microsoft Entra ID. For now (DEC-0010)
  sdlc_ui verifies the IAP assertion and forwards the user's ID and email; the agent runtime and user_agent_mcp
  accept them only from declared service accounts proven by their Google ID token (no proof only in the local
  environment), and teams come from `config/env/<env>/users.yaml`. Google account tokens on every surface
  (DEC-0001, DEC-0009) return with `identity.mode: oauth`. Scheduled and
  event-triggered runs act as a system identity with the event's metadata; scheduled runs count as
  event-triggered.

**Teams, access and configuration**
- Teams and user groups are declared only in configuration (YAML under `config/`, published to a configuration
  bucket that a person activates per environment). A user can be in many. Each team maps its Jira project,
  Confluence spaces and any number of repositories.
- Workflows, skills and tools are granted per team or user group. A team run gets the intersection of the
  starter's and the team's permissions, plus everyone's grants. Teams override only declared workflow
  parameters; no forks.
- Knowledge sources carry `tags`; teams, team roles and user groups carry `knowledge_tags` (DEC-0022). The tag
  `everyone` opens a source to broad context, and to a team's context only if the team lists it. Sources are no
  longer listed on teams directly.
- Sessions, runs, artifacts and secrets belong to one user and are visible to no one else; the exception is team
  artifacts, written only by the system identity and readable by the team's members (DEC-0030).

**Agents and MCP servers**
- Python, Google ADK (latest stable), ADK graph workflows, on Agent Runtime. Interactive agents in
  `interactive_agents/` (user_agent); event-based agents in `event_based_agents/` (ci_workflow_agent,
  operations_agent) on their own deployment, whose service account is the system identity. Every model runs
  on Vertex AI. Skills use the latest stable SKILL.md format.
- Always exactly two MCP servers under `mcp_servers/` (NFR-ARCH-006): `user_agent_mcp` for user calls
  (DEC-0002) and `event_agent_mcp` for unattended runs (DEC-0007), internal ingress from the event deployment
  only, with system connection PATs as environment variables from Secret Manager. They enforce tool access
  themselves with shared code in `libs/` (DEC-0005), apply approximate rate limits on tool calls, and proxy
  knowledge requests with the caller's readable knowledge tags as the filter (DEC-0022); the user token never
  leaves user_agent_mcp. No tool accepts or returns a secret. MCP: the current stable specification revision
  (2026-07-28).
- Knowledge lookup is the global `knowledge-lookup` skill with its tools (no team extension); a design
  specification records the knowledge tags it was grounded in, for the event agents (DEC-0022).
- ci_workflow_agent edits code and runs tests in a Cloud Run job (`code_workspace/`).

**SDLC flow** (FR-SDLC-*, after the AI-native SDLC playbook and the Elephant-Goldfish Model; plan:
[docs/plans/implementation-plan.md](docs/plans/implementation-plan.md))
- user_agent: knowledge search and brainstorming in chat (broad scope; a predefined workflow sets the team
  scope, and changing it needs the user's confirmation in chat); features and user stories and a design
  specification, reviewed by fresh-context reviewers and kept as the user's own artifacts. Only when the user
  asks for a write to Jira, Confluence or a repository do the artifacts go to the team's sdlc-control
  repository as a pull request; a person merging it approves them, then the write follows and is recorded
  there (DEC-0012). No step depends on a Jira status.
- ci_workflow_agent: after the design is merged on the control repository, a `plan.md` pull request there,
  then an implementation pull request in each target repository; two review workflows on every pull request,
  security vulnerability analysis and quality assurance analysis. Every agent pull request carries the Jira
  keys of its user stories or feature.
- operations_agent: deployments, alerts and log analysis, incidents and bugs; first for the platform's own
  services in development, Jira only, no pre-approved runbooks.
- No agent approves or merges its own work. Results of unattended runs go back to the systems involved.
- Human tasks are answered by the run's own user in sdlc_ui, in the Gemini Enterprise conversation for runs
  started there, or by Jira, Confluence or Git approvals; they are signalled only inside the platform.
  Findings become Jira tasks.
- All events go to the event gateway, which triages them by metadata.
- Connectors: GitHub, Bitbucket, Jira and Confluence, cloud and Data Center editions; the first phase delivers
  Jira, GitHub and Bitbucket.

**Data, knowledge and operations**
- No operations database for now (DEC-0003). Artifacts and users' connection secrets live in the artifact
  bucket, scoped per user; secrets are encrypted by user_agent_mcp with a key from Secret Manager; artifacts
  are deleted after 7 days; no Data Access logging or key rotation for now (DEC-0006). Every other secret:
  Secret Manager, as environment variables.
- Knowledge: one ingest service identity; every record carries its `source_id` and its source's tags. Knowledge
  Search is an MCP server (knowledge_mcp, internal-only ingress, called only by the MCP servers) that knows no
  configuration and filters plainly by the tags in each query, so ingest and search are replaceable (DEC-0022). The first store is JSONL files that the
  knowledge ingest job (by hand or on a schedule) publishes to the knowledge bucket and Knowledge Search loads from
  there without a rebuild (DEC-0026); PostgreSQL is the next upgrade.
- Telemetry: standard OpenTelemetry, no step transcripts. Audit records: structured JSON with a unique tag in
  the standard Cloud Logging bucket, 30 days.
- Environments for now: local Docker Compose and the Google Cloud development project.
- Hosting: Google Cloud, single region europe-west3, multi-zone in production; 99.5% availability; under
  5 s average response for application components (agent responses excluded).

## Building components

- Each deployable component lives in its own root folder (`sdlc_ui/`, `mcp_servers/user_agent_mcp/`,
  `mcp_servers/event_agent_mcp/`, `a2a_router/`, `interactive_agents/`, `event_based_agents/`, `knowledge_search/`, `knowledge_ingest/`, `event_gateway/`, `code_workspace/`, `config/`, `infra/`; shared libraries in
  `libs/`). No imports from another component's folder; code shared between components goes in a library.
- Python components and libraries are members of one uv workspace (root `pyproject.toml`, one root `uv.lock`;
  add each new one to `members` and `[tool.uv.sources]` there). A component declares the `sdlc-*` libraries it
  uses as plain dependencies. Its image builds from the repository root
  (`docker build -f <component>/Dockerfile .`) with `uv sync --frozen --no-dev --no-editable --package <name>`.
  `sdlc_ui` builds from its own folder.
- Packages for a regulated environment without repository access (NFR-OPS-004, DEC-0025):
  `uv run python tools/stage_build.py <component>|--all` writes `.build/agentic-sdlc-<commit>/`, with one
  self-contained build folder per component, laid out as in the image.
  - The source of the component and its libraries (plain files, no wheels) and the files its Dockerfile copies
    always run from `/app`.
  - Agents (interactive and event-based): the folder is `/`, with `app/` holding the source and `agent_app.py`.
  - Other components: the folder is `/app`, with `main.py` beside the source.
  - Both launchers call the component's `main()`.
  - A `pyproject.toml` lists the third-party dependencies pinned from `uv.lock`.
  - The staged Dockerfile only copies the folder, installs those dependencies (and uv) from the build argument
    `PYTHON_INDEX_URL` (default PyPI), sets the variables and runs the launcher. It is generated from the
    component's own, which keeps a `FROM ... AS build` stage followed by the runtime stage and a versioned uv image.
  - `sdlc_ui` is copied as it is (every file git sees in its folder, its own Dockerfile with the build argument
    `NPM_CONFIG_REGISTRY`).
  - `--config-env <env>` (repeatable) adds `config/<env>/`: the environment's compiled bundle, activated, in the
    configuration bucket's layout (`store/`, copied to the bucket's root), and the YAML it came from (`source/`).
- Every dependent service URL is an environment variable, listed in the component's README.
- Local testing uses Docker Compose with environment-variable profiles; any component can point at the
  development Google Cloud environment instead of a local container.
- Google Cloud access, including Gemini on Vertex AI, uses gcloud credentials (Application Default
  Credentials) locally; no service-account keys. The MCP servers' store mount is a git-ignored folder
  (`local` profile) or the development bucket through Cloud Storage FUSE (`gcp-dev` profile).
- Concepts are written as `status: draft`. Never mark a concept `stable` or add a `human:` verification;
  that is the user's review. Editing a reviewed concept in substance sets it back to `draft`.
- Links are relative (OKF 0.3). Extension keys start with `x-`.
- Record every bundle change as a line in [spec/log.md](spec/log.md), newest first under `## YYYY-MM-DD`.
- After every change run `uv run python tools/okf_bundle.py build` (regenerates the `index.md` files
  below the root, `spec/traceability.md` and the `nav` in `mkdocs.yml`; never edit those by hand),
  then `uv run python tools/okf_bundle.py lint`, which must report 0 problems.

## Docs site

`mkdocs.yml` publishes `spec/` with Material for MkDocs, plus the pages under `docs/` (added by the hook,
listed under Docs in the generated nav). [tools/mkdocs_okf.py](tools/mkdocs_okf.py)
renders each concept's frontmatter title, type, status and description as the page header.

Docs dependencies are pinned in `pyproject.toml` (`docs` group) and `uv.lock`; run them through uv,
not a global `mkdocs`.

- Preview: `uv run mkdocs serve`
- Check: `uv run mkdocs build --strict` (must pass with no warnings)

## Commits

- Commit messages describe the change only: no AI-tool attribution, `Co-Authored-By` trailers or
  generated-by mentions.
