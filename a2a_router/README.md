# a2a_router

The one A2A entry point to user_agent, for Gemini Enterprise and every later surface that speaks A2A
([component](../spec/components/a2a-router.md), [DEC-0017](../spec/decisions/DEC-0017.md)). It verifies the user's
own Google token, then forwards the user to user_agent the way sdlc_ui does; the token goes no further.

Cloud Run service, public; every request but the agent card and health needs a valid user token.

## Architecture

```mermaid
sequenceDiagram
  participant GE as Gemini Enterprise
  participant R as a2a_router
  participant S as Artifact bucket (a2a/)
  participant UA as user_agent engine
  GE->>R: GET /.well-known/agent-card.json
  GE->>R: POST / message/stream (Bearer: user's Google token)
  R->>R: verify token: OAuth client of an a2a surface,<br/>allowed domain, not blocked
  R->>S: find or create the conversation (contextId → session)
  R->>UA: create session (email, sdlc_surface) / stream query<br/>as the router's service account
  UA-->>R: events (text, tool cards, workflow questions)
  R-->>GE: A2A events, a workflow question as input-required
  R->>S: keep the task, so a question survives scale-to-zero
  GE->>R: next message answers the question
```

- `GET /.well-known/agent-card.json`: one JSON-RPC interface at `PUBLIC_URL/` for A2A 1.0 and v0.3 (Gemini
  Enterprise speaks v0.3; ask for 1.0 with `A2A-Version: 1.0`), streaming, and an OAuth 2.0 scheme with Google's
  endpoints and the `openid email` scopes.
- `POST /`: send and stream a message, get and cancel a task.
  - **Who.** The bearer token must be the user's Google token, issued to an OAuth client listed under
    `identity.clients.<surface>` for a surface marked `a2a: true`, of an allowed domain and not blocked
    (`sdlc_identity`, mode `oauth`). Anything else is 401, audited with its reason.
  - **A turn.** The conversation (`contextId`) is one user_agent session of that user, created with their email and
    `sdlc_surface` in its state; user_agent then narrows the tools to that surface's.
  - **Workflow questions** (review findings, an approval, a merge) become `input-required` with the question as
    short text; the next message in the conversation answers it.
- Tasks and conversations live under `a2a/` of the artifact bucket, each user's under their own ID.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8082` | Port (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment; the active bundle must be for it |
| `CONFIG_SOURCE` | required | `gs://<configuration bucket>` or a folder |
| `PUBLIC_URL` | required | The router's URL, published in the agent card |
| `AGENT_URL` | required | user_agent's engine URL |
| `AGENT_AUTH` | `google` | `google` (the router's access token), or `none` against a local runtime |
| `STORE_BUCKET` | required | The artifact bucket, for `a2a/`; `STORE_DIR`, a folder, locally only |
| `SDLC_UI_URL` | - | Linked from a long workflow question |
| `CONFIG_REFRESH_SECONDS` | `30` | How often the active bundle is re-checked |
| `LOG_LEVEL` | `INFO` | Minimum log level |

The surface and its OAuth clients are declared in `config/surfaces.yaml` (`a2a: true`) and
`config/env/<env>/identity.yaml` (`clients`).

## Build and test

```sh
cd a2a_router && uv run pytest
docker build -f a2a_router/Dockerfile -t a2a-router .   # from the repository root
```

## Run locally

```sh
SDLC_ENV=local CONFIG_SOURCE=.data/config PUBLIC_URL=http://localhost:8082 STORE_DIR=.data/a2a \
AGENT_URL=http://localhost:8085/v1/local AGENT_AUTH=none uv run sdlc-a2a-router
```

A real client still needs a Google token issued to a declared OAuth client.

## Deploy to Google Cloud

Terraform: [infra/gcp/a2a_router.tf](../infra/gcp/a2a_router.tf). Runs as `sdlc-dev-a2a-router`, may use Agent
Runtime, reads the configuration and `a2a/` of the artifact bucket.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -f a2a_router/Dockerfile -t $REPO/a2a-router:$TAG . && docker push $REPO/a2a-router:$TAG
# infra/gcp/dev.tfvars: a2a_router_image = "$REPO/a2a-router:$TAG"
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

Register the agent in Gemini Enterprise with the card at `$(terraform -chdir=infra/gcp output -raw a2a_router_url)/.well-known/agent-card.json`
and an OAuth client; add that client ID under `identity.clients.gemini_enterprise` and publish the configuration.

## Operations

`gcloud logging read 'resource.labels.service_name="a2a-router" AND jsonPayload.log_type="sdlc_audit"'` shows
each refusal with its reason (`no_token`, `invalid_token`, `expired`, `undeclared_client`, `wrong_domain`, `blocked`, …) and each turn.
