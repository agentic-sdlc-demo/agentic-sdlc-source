# Configuration samples

A complete environment, annotated. Every value is a placeholder (`example.test`, `example-org`); the committed copy
is [config/env/example/](../../config/env/example/), which you copy to `config/env/<env>/` (git-ignored) and fill
in. Attribute details: [reference](reference.md).

## `env/<env>/identity.yaml`

Google Cloud (`dev`): surfaces prove themselves with their service account's ID token.

```yaml
mode: caller_token
allowed_domains: [example.test]           # Cloud Identity domains users must belong to
callers:                                  # per surface: service accounts that may forward a user
  sdlc_ui: [sdlc-dev-sdlc-ui@<project>.iam.gserviceaccount.com]
  user_agent: [sdlc-dev-interactive-agents@<project>.iam.gserviceaccount.com]
  event_agents: [sdlc-dev-event-agents@<project>.iam.gserviceaccount.com]
clients:                                  # per A2A surface: OAuth clients users' Google tokens are issued to
  gemini_enterprise: [000000000000-example.apps.googleusercontent.com]
```

Local: no proof, the caller names its surface in `X-SDLC-Surface`. Refused in any other environment.

```yaml
mode: trusted_header
allowed_domains: [example.test]
callers:
  sdlc_ui: [local]
  user_agent: [local]
```

## `env/<env>/users.yaml`

```yaml
users:
  ada@example.test:
    teams: [payments, payments:lead]      # member role, plus the lead role
  grace@example.test:
    teams: [platform]
    user_groups: [early-adopters]
```

A user not listed is in no team and gets only `everyone` grants.

## `env/<env>/blocked.yaml`

```yaml
blocked:
  - email: mallory@example.test
    reason: Left the company 2026-11-01
  - user_id: "123456789012345678901"     # Google account ID
    reason: Compromised account
```

## `env/<env>/user_groups.yaml`

```yaml
user_groups:
  early-adopters:
    description: People who try new workflows and tools first.
    teams: [payments:lead]                # every payments lead is a member
    tool_groups: [implementation]         # given in their own runs only; a team run keeps only the team's grants
```

## `env/<env>/teams/payments.yaml`

The file name is the team ID.

```yaml
name: Payments
description: Payment services.
roles: [member, lead]
tool_groups: [jira, repositories, control, implementation]   # only needed for groups without `everyone: true`
knowledge_tags: [payments-code, everyone]   # sources carrying these tags (DEC-0022)
role_grants:
  lead: {knowledge_tags: [ledger]}
reviews:                                  # optional; these are the defaults
  security: {jira_min_severity: major}
  quality: {jira_min_severity: major, max_minor_comments: 5}

systems:
  jira:
    - provider: jira_cloud
      base_url: https://example.atlassian.net
      project: PAY
      default: true                       # one default when a list has more than one entry
      epic_type: Epic
      feature_type: Story
      story_type: Subtask                 # team-managed projects: Subtask; company-managed: Sub-task
    - provider: jira_cloud
      base_url: https://example.atlassian.net
      project: CARD
  confluence:
    - provider: confluence_cloud
      base_url: https://example.atlassian.net/wiki
      space: PAY
  repositories:
    - provider: github
      repo: example-org/payments-service
      design_path: docs/specs
      default: true
      workspace:                          # how the Code Workspace builds and tests it; without it, CI alone proves a change
        setup: ["pip install -e .[test]"]
        test: ["pytest -q"]
        lock:                             # optional (DEC-0027): regenerate the lockfile when a manifest changes
          when: ["pyproject.toml"]
          run: ["uv lock"]
          files: ["uv.lock"]
    - provider: github
      repo: example-org/payments-gateway
  control_repo:                           # approved artifacts and the record of agent writes; one per team
    provider: github
    repo: example-org/payments-sdlc-control
```

## `env/<env>/sources/<id>.yaml`

A folder in the build checkout, readable by everyone:

```yaml
# sources/platform-spec.yaml
name: Platform specification
description: This platform's requirements, components and decisions.
tags: [everyone, platform-docs]   # readable by everyone; teams that list everyone see it in their context
kind: folder
location: spec
include: ["**/*.md"]
exclude: ["traceability.md", "**/index.md"]
link: https://github.com/example-org/agentic-sdlc/blob/main/spec/{path}
classification: internal
```

A private GitHub repository, for the teams that list it:

```yaml
# sources/payments-code.yaml
name: Payments code
description: The payments service's code, README and API definitions.
kind: git
location: https://github.com/example-org/payments-service.git
ref: main
include: ["**/*.md", "src/**/*.py", "openapi/**/*.yaml"]
exclude: ["**/node_modules/**", "dist/**"]
credential: payments-code-read          # Secret Manager secret with a read-only token (locally: INGEST_SECRET_PAYMENTS_CODE_READ)
classification: confidential
extract: true
```

A Bitbucket Data Center repository with an HTTP access token:

```yaml
# sources/ledger-docs.yaml
name: Ledger docs
description: Ledger architecture decisions and runbooks.
kind: git
location: https://bitbucket.example.com/scm/led/ledger-docs.git
ref: release/2026.11
include: ["docs/**/*.md", "adr/**/*.md"]
credential: ledger-docs-read
credential_scheme: bearer
link: https://bitbucket.example.com/projects/LED/repos/ledger-docs/browse/{path}?at={ref}
classification: internal
extract: false
```

## `env/<env>/system.yaml`

The system identity of unattended runs.

```yaml
tool_groups: [repositories, ci_read, ci_write, code_workspace, ci_review_read, ci_review_write]
knowledge_tags: [platform-docs, payments-code]
teams: [payments]                         # the teams unattended runs may act on
machine_users:
  github: example-sdlc-bot                # login of the machine user (token: secret system-pat-github)
  jira_cloud: sdlc-bot@example.test       # the system Jira account (token: secret system-pat-jira)
simulation:                               # leave out where only real webhooks may start runs
  teams: [payments]
```

## Shared files (committed)

`tool_groups.yaml`: a group per capability; `everyone: true` gives it to all users.

```yaml
tool_groups:
  knowledge:
    everyone: true
    description: Search the knowledge sources you may read.
    tools: [knowledge_search, knowledge_graph]
  ci_review_write:                        # no everyone: system groups are given in system.yaml only
    description: Comment-only reviews and finding tasks.
    tools: [pull_request_review, finding_task]
```

`surfaces.yaml`: which groups each surface may use.

```yaml
surfaces:
  sdlc_ui:
    description: The platform's web UI and its backend.
    tool_groups: [identity, artifacts, connections, connection_secrets, knowledge, jira, repositories, control, implementation]
  gemini_enterprise:
    description: Gemini Enterprise through the A2A router.
    a2a: true
    tool_groups: [identity, artifacts, connections, knowledge, jira, repositories, control, implementation]
  event_agents:
    description: The event agents as the system identity.
    system: true
    tool_groups: [repositories, ci_read, ci_write, code_workspace, ci_review_read, ci_review_write]
```

`subscriptions.yaml`: an event that starts an unattended run.

```yaml
subscriptions:
  ci_implement:
    description: A feature's pull request merged into main on a control repository.
    agent: ci_workflow_agent
    workflow: implement
    event: {provider: github, type: pull_request, action: closed}
    filters:
      repository: control_repo            # control_repo | repository | any
      merged: true
      base_branch: ^main$
      head_branch: ^agentic-sdlc/feature/(?P<control_id>F-[0-9]{8}-[a-z0-9-]+)$   # named groups become inputs
    requesters: [user_agent]              # who may also ask for it over A2A
    inputs: [repo, feedback, revision]    # what a request may add
    writes: [implementation_open_pull_request, pull_request_comment, workspace_run]
    limits: {minutes: 25, workspace_runs: 5, file_reads: 60}
```

`limits.yaml`:

```yaml
rate_limits:
  tool_calls:
    per_user_per_minute: 120
    per_team_per_minute: 1200
    overrides:
      - id: leads
        to: {teams: [payments:lead]}
        per_user_per_minute: 240
```

`providers.yaml` and `platform.yaml` rarely change; see the files themselves.
