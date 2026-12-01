# Configuration

Everything about who may do what is declared in [config/](../../config/README.md), never in code: surfaces, tool
groups, teams and their systems, users, user groups, knowledge sources, the system identity, event subscriptions and
rate limits. The MCP servers, the A2A router and the event gateway read the **active bundle** and decide from it,
deny by default.

- [Reference](reference.md): every attribute of every file, generated from the JSON Schemas.
- [Samples](samples.md): a complete, annotated set of files for one environment.

## Files

```text
config/
├── platform.yaml          shared: artifact limits
├── tool_groups.yaml       shared: named sets of tools
├── surfaces.yaml          shared: each surface and the tool groups it may use
├── limits.yaml            shared: rate limits on tool calls
├── providers.yaml         shared: GitHub, Bitbucket, Jira, Confluence; cloud and Data Center
├── subscriptions.yaml     shared: events that start unattended runs
├── schemas/               one JSON Schema per kind
├── src/sdlc_config/       the sdlc-config CLI (validate, publish, activate, show, diff)
└── env/
    ├── example/           committed template; copy it to env/<env>/
    └── <env>/             git-ignored: local, dev, ...
        ├── identity.yaml      identity mode, domains, callers, OAuth clients
        ├── users.yaml         users and their teams, roles and user groups
        ├── blocked.yaml       users refused everywhere
        ├── user_groups.yaml   user groups and their grants
        ├── system.yaml        the system identity of unattended runs
        ├── teams.yaml | teams/<id>.yaml       teams, their grants and systems
        └── sources.yaml | sources/<id>.yaml   knowledge sources
```

**Shared** files hold what is the same in every environment and are committed. **Environment** folders hold
emails, service accounts, client IDs, domains and repositories, so they are git-ignored; only `env/example/` is
committed. Never put a secret in any of these files: secrets are named (for example a source's `credential`) and
their values live in Secret Manager.

Teams and sources may be one file each (`teams/payments.yaml` holds the body of team `payments`) or listed together
in `teams.yaml` / `sources.yaml`; an ID defined twice is refused.

> **Team context (accepted, not yet built).** [DEC-0020](../../spec/decisions/DEC-0020.md) adds a folder per team,
> `teams/<id>/` with `instructions.md`, `skills/<skill>.md` extensions and `templates/{feature,design,plan}.md`.
> `env/example/teams/payments/` shows the shape; the services do not read it yet.

## The access model

```mermaid
flowchart LR
  subgraph Declared
    TG[tool_groups.yaml<br/>tools per group]
    SF[surfaces.yaml<br/>groups per surface]
    TM[teams<br/>tool_groups, knowledge_tags,<br/>role_grants]
    UG[user_groups.yaml<br/>tool_groups, knowledge_tags]
    US[users.yaml<br/>teams, roles, groups]
    EV[everyone: true on a group;<br/>the tag everyone]
  end
  US --> M{Member of}
  M --> TM
  M --> UG
  TM & UG & EV --> G[Grants]
  G --> I((Effective<br/>tools))
  SF --> I
```

A tool is listed and allowed only when **both** hold:

1. the **user is given** one of its tool groups: `everyone: true` on the group, or `tool_groups` on one of their
   teams, team roles (`role_grants`) or user groups; and
2. the **calling surface** lists that group in `surfaces.yaml`.

In a **team run** (a workflow scoped to a team, header `X-SDLC-Team`), only what that team (any of its roles) or
everyone gives is kept, so a user's other teams and user groups do not leak into the team's work.

**Knowledge sources are reached by tags** (DEC-0022). A source lists `tags`; a team, team role or user group lists
`knowledge_tags`; one tag can be shared by any number of sources and holders. In a user's **broad context** (chat
with no team) they read the sources tagged `everyone` and every source carrying a tag of their teams, roles or
user groups. In a **team's context** they read the sources carrying a tag of that team or of their role in it;
sources tagged `everyone` only if the team lists `everyone`. Listing `sources` on a team, role, group or
`system.yaml`, and `everyone: true` on a source, still work for now but are deprecated: `validate` warns.

The **system identity** of unattended runs gets only `system.yaml`'s `tool_groups` and `knowledge_tags`, never `everyone`
grants, only on the teams it lists, and a write tool only when the run's subscription lists it under `writes`.

Anything given to no one is available to no one; `validate` warns about it.

## Lifecycle

```mermaid
flowchart LR
  E[Edit YAML] --> V[validate]
  V --> D[diff against active]
  D --> P[publish<br/>immutable bundle]
  P --> A[activate<br/>by a person]
  A --> S[Services pick it up<br/>within 30 s]
  A -. roll back .-> A
```

```sh
uv run sdlc-config validate --env dev                                  # schemas and cross-references
uv run sdlc-config diff     --env dev --base gs://<config bucket>@active   # who gains or loses which tools
uv run sdlc-config publish  --env dev --to gs://<config bucket>        # prints the version
uv run sdlc-config activate --env dev --to gs://<config bucket> --version <version>
uv run sdlc-config show     --env dev --to gs://<config bucket>        # versions and activations
```

Locally: `uv run sdlc-config publish --env local --to .data/config --activate`.

- A bundle's **version** is a hash of its environment and content; a bundle that does not match its version is
  refused.
- **Activation** rewrites only `active.json` and records who activated what under `activations/`. Rolling back is
  activating the previous version.
- Services re-read `active.json` every `CONFIG_REFRESH_SECONDS` and switch without a restart. Without a verified
  bundle they refuse every request.
- `diff` takes `--base` and `--head` as a folder, `git:<ref>`, or `<folder | gs://bucket>@<version | active>`;
  `--head` defaults to the working tree.
- Only a person activates. Review the `diff` before every activation.

## Common tasks

| Task | Where | Then |
|---|---|---|
| Add a user to a team | `env/<env>/users.yaml`: `ada@example.test: {teams: [payments]}`; a role: `payments:lead` | validate, diff, publish, activate |
| Block a user | `env/<env>/blocked.yaml`: `{email: ..., reason: ...}` | publish, activate |
| Add a team | `env/<env>/teams/<id>.yaml` with `name`, `description`, `roles`, `systems` | users in `users.yaml`; publish |
| Give a team a repository | `systems.repositories[]` in the team file; `workspace` commands to let the Code Workspace build it | publish |
| Set a team's control repository | `systems.control_repo` (unique across teams) | create the repository with a `main` branch; give the machine user write access |
| Let unattended runs act for a team | add the team to `system.yaml` `teams` | the machine users need access to its repositories and Jira |
| Give a tool to everyone | `everyone: true` on its group in `tool_groups.yaml` | surfaces must list the group |
| Give a tool to some people | a user group in `user_groups.yaml` with `tool_groups`, members in `users.yaml` or through `teams` | publish |
| Add a knowledge source | `env/<env>/sources/<id>.yaml` with `tags`; `credential` names a Secret Manager secret | a tag someone holds (`everyone`, or a team's/group's `knowledge_tags`), publish, run a knowledge refresh |
| Change review severities | the team's `reviews.security` / `reviews.quality` | publish |
| Allow simulated events | `system.yaml` `simulation.teams` | publish |
| Turn a subscription off | `enabled: false` in `subscriptions.yaml` | publish |
| Add a surface | `surfaces.yaml`, callers or `clients` in `identity.yaml` | publish |

## Checks

- `uv run sdlc-config validate --env <env>` checks every file against its schema, then the cross-references, among
  them:
  - users name existing teams, roles and user groups; grants name existing tool groups and sources; a tool is in
    one group only; surfaces name existing groups;
  - each system list has exactly one `default` when it has more than one entry; no Jira project, space or
    repository is listed twice; a control repository is not also a product repository or another team's;
  - `trusted_header` is used only in the local environment; a caller or client belongs to one surface;
  - `system.yaml` names existing teams, sources and providers, its groups are on a `system: true` surface, and
    `simulation.teams` are among its teams;
  - subscriptions' branch filters are valid regular expressions and their `requesters` are user surfaces;
  - git sources use https and name a credential where they need one; folder sources stay inside the ingest root.

  Warnings (it still compiles) cover a tool group or source given to no one, no users, no callers or clients, no
  system teams and no machine users.
- `config/tests/` compile the example and shared files: `uv run pytest config`.
