# sdlc_directory

A user's teams, team roles and user groups ([Directory](../../spec/components/directory.md); FR-TEAM-001,
[DEC-0010](../../spec/decisions/DEC-0010.md)), from the users each environment declares in
`config/env/<env>/users.yaml`. No directory service is called.

```mermaid
flowchart LR
  U[users.yaml<br/>email → teams, team:role, user_groups] --> D[Directory]
  G[user_groups.yaml<br/>teams: payments, payments:lead] --> D
  D --> M[Membership: teams, roles, user groups]
```

A user not listed is in no team. A user group's `teams` adds those teams' (or one role's) members to the group.

## Build and test

```sh
cd libs/sdlc_directory && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_gateway, sdlc_policy, config.
