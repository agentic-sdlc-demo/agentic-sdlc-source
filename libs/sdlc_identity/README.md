# sdlc_identity

Who the user (or calling service) of a request is ([Identity](../../spec/components/identity.md);
[DEC-0010](../../spec/decisions/DEC-0010.md), DEC-0001, DEC-0009, [DEC-0017](../../spec/decisions/DEC-0017.md)).

```mermaid
flowchart TB
  R[Request headers] --> M{identity.mode}
  M -- caller_token --> C[Google ID token of a declared caller<br/>+ X-SDLC-User-Id / -Email]
  M -- trusted_header<br/>local only --> T[X-SDLC-Surface + user headers]
  M -- oauth --> O[User's Google token<br/>issued to a declared client]
  C & T & O --> K[Allowed domain? not a service account?<br/>not blocked?]
  K --> I[Identity: user, email, surface]
  K -- no --> X[Rejected: reason]
```

- `identify` follows `identity.mode` in the active configuration; every mode then requires an allowed domain, no
  service account as the user, and no block.
- System callers (event_agent_mcp): an ID token of a service account declared for a `system: true` surface, never a
  forwarded user.
- Google tokens are verified against Google's signing keys or by introspection and cached for 300 seconds.
- Rejections carry a reason (`no_token`, `wrong_audience`, `undeclared_caller`, `undeclared_client`, `wrong_domain`,
  `blocked`, …) that callers audit; never the token.

## Build and test

```sh
cd libs/sdlc_identity && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_agent_mcp, a2a_router, event_gateway, knowledge_search.
