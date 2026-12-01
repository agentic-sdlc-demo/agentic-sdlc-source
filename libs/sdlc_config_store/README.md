# sdlc_config_store

The bundle format, the active-version pointer, and `ConfigStore`, which services use to read the active bundle from a
folder or the configuration bucket ([Configuration Registry](../../spec/components/configuration-registry.md);
FR-CFG-001, FR-CFG-003, FR-CFG-005).

```mermaid
flowchart LR
  subgraph Location["CONFIG_SOURCE: folder or gs://bucket[/prefix]"]
    B[bundles/VERSION.json<br/>immutable]
    A[active.json<br/>the active version]
    H[activations/TIME.json<br/>who, what, when]
  end
  CS[ConfigStore] -- "every refresh_seconds:<br/>generation changed?" --> A
  CS -- "load + verify hash" --> B
  CS --> SVC[Service: bundle or ConfigUnavailable]
```

- A bundle's version is a hash of its environment and content; a bundle that does not match is refused, as is one
  for another environment (`SDLC_ENV`).
- `ConfigStore` re-reads `active.json` at most every `CONFIG_REFRESH_SECONDS` and loads a new bundle only when it
  changed; activation takes effect without a restart.
- Without a verified bundle it raises `ConfigUnavailable` and the service refuses the request (fail closed).

Writing bundles and activating them is `sdlc-config`'s job ([config](../../config/README.md)).

## Build and test

```sh
cd libs/sdlc_config_store && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_agent_mcp, a2a_router, event_gateway, knowledge_ingest, config (`sdlc-config`).
