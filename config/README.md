# config

The platform's declared access model ([Configuration Registry](../spec/components/configuration-registry.md);
FR-CFG-001 to FR-CFG-005): YAML in this folder, each kind validated against its JSON Schema in `schemas/`, compiled
into a versioned bundle and published to the configuration bucket. Services use a bundle only once a person
activates it. Also the `sdlc-config` CLI.

Full guide: [Configuration](../docs/configuration/README.md) · every attribute: [reference](../docs/configuration/reference.md)
· complete examples: [samples](../docs/configuration/samples.md).

## Architecture

```mermaid
flowchart LR
  Y[YAML: shared files +<br/>env/ENV/] --> V[sdlc-config validate<br/>schemas + cross-checks]
  V --> C[compile<br/>grants, policy inputs]
  C --> P[publish<br/>bundles/VERSION.json]
  P --> A[activate<br/>active.json + activations/]
  A --> S[(Configuration bucket<br/>or .data/config)]
  S -. "every 30 s" .-> SV[user_agent_mcp, event_agent_mcp,<br/>a2a_router, event_gateway,<br/>knowledge_ingest]
```

| File | Declares |
|---|---|
| `platform.yaml` | Artifact size and content types |
| `tool_groups.yaml` | Named sets of tools; `everyone: true` gives one to everyone |
| `surfaces.yaml` | Each surface and the tool groups it may use; `system: true` and `a2a: true` surfaces |
| `limits.yaml` | Rate limits on tool calls per user and team, with overrides |
| `providers.yaml` | Connection providers (GitHub, Bitbucket, Jira, Confluence; cloud and Data Center) |
| `subscriptions.yaml` | Events that start unattended runs, what a request may add, and each run's writes and limits |
| `env/<env>/identity.yaml` | Identity mode, allowed domains, each surface's callers or OAuth client IDs |
| `env/<env>/users.yaml` | Users by email with their teams (`team` or `team:role`) and user groups |
| `env/<env>/blocked.yaml` | Users refused on every surface |
| `env/<env>/teams.yaml` or `teams/<id>.yaml` | Teams: roles, grants (`tool_groups`, `knowledge_tags`, `role_grants`), `reviews`, and `systems` (Jira, Confluence, repositories, `control_repo`) |
| `env/<env>/teams/<id>/` | The team's context (DEC-0020, DEC-0023): `instructions.md` (an addendum to the agents' instructions), `skills/<global skill>.md` (an extension of that skill), `skills/<id>-<words>/SKILL.md` (a skill of the team's own, loaded on demand in the team's context), `templates/<feature\|design\|plan>.md` (the document's structure; it must keep the headings the skill's rules need). UTF-8, at most 32 KiB a file; `validate` checks names, sizes and the tools a team skill lists; `diff` lists what changed |
| `env/<env>/user_groups.yaml` | User groups and their grants; `teams` adds teams' members |
| `env/<env>/sources.yaml` or `sources/<id>.yaml` | Knowledge sources (git or folder), classification, credential name |
| `env/<env>/system.yaml` | The system identity: tool groups, sources, teams, machine users, simulation |

Shared files are committed; `env/<env>/` is git-ignored except `env/example/`. No secret ever goes in this folder.

## CLI

```sh
uv run sdlc-config validate --env local
uv run sdlc-config publish  --env local --to .data/config --activate                  # local
uv run sdlc-config diff     --env dev   --base gs://<config bucket>@active                # what would change
uv run sdlc-config publish  --env dev   --to gs://<config bucket>                         # development: publish...
uv run sdlc-config activate --env dev   --to gs://<config bucket> --version <version>     # ...then activate
uv run sdlc-config show     --env dev   --to gs://<config bucket>                         # versions and activations
```

`--dir` points at another config folder (default: this one). `diff` takes `--base` and `--head` as a folder,
`git:<ref>`, or `<folder | gs://bucket>@<version | active>`.

## Build and test

```sh
cd config && uv run pytest
```

## Deploy

Nothing is deployed from here: `publish` and `activate` write to the configuration bucket
(`terraform output -raw config_bucket`), and services pick up the active version within `CONFIG_REFRESH_SECONDS`.
Rolling back is activating the previous version.
