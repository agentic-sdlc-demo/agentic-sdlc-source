# sdlc_policy

The Access Policy ([component](../../spec/components/access-policy.md); FR-AUTHZ-001 to FR-AUTHZ-007,
FR-TEAM-002, [DEC-0005](../../spec/decisions/DEC-0005.md)): the effective policy from declared grants and the
surface's tool groups, decided deny by default with the matching rule named, and approximate per-instance rate limits
on tool calls.

```mermaid
flowchart LR
  M[Membership<br/>sdlc_directory] --> G[Grants: everyone, teams,<br/>team roles, user groups]
  S[Surface's tool groups] --> E{Allowed?}
  G --> E
  T[Team run?<br/>X-SDLC-Team] -- "keep only the team's<br/>and everyone's grants" --> E
  E --> D[Decision + rule]
  E --> RL[Rate limit<br/>per user, per team]
```

- A tool is allowed when the user is given one of its groups and the surface lists that group; in a team run only
  that team's and everyone's grants count. The same for knowledge sources.
- `system_policy`: the system identity's tool groups and sources from `system.yaml`, never `everyone` grants.
- Rate limits are per instance (approximate): `limits.yaml`, with overrides for teams, roles or user groups.

## Build and test

```sh
cd libs/sdlc_policy && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_agent_mcp, config.
