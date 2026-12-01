# sdlc_service

HTTP service basics shared by the platform's services: the `/healthz` route, `serve()`, which runs a Starlette app with
uvicorn on the port Cloud Run (or Docker Compose) gives in `PORT`, and `objects`, a small object store over a folder or
a Cloud Storage bucket (create-if-absent writes, listing by prefix).

```mermaid
flowchart LR
  APP[Starlette app + routes] --> SV["serve(app, default_port)"]
  SV --> UV[uvicorn on HOST:PORT]
  H["/healthz"] --> APP
  ST[objects: folder or gs://] --> APP
```

| Variable | Default | Meaning |
|---|---|---|
| `HOST` | `0.0.0.0` | Interface to listen on |
| `PORT` | the service's default | Port to listen on |

Cloud Run reserves paths ending in `z`: `/healthz` answers its probes only.

## Build and test

```sh
cd libs/sdlc_service && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: every HTTP service.
