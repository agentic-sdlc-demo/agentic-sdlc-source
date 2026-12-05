# Local development

Everything builds and tests on a workstation; the interactive path (sdlc_ui → user_agent → user_agent_mcp →
knowledge_search) also runs end to end in Docker Compose. The unattended path (event gateway, ci_workflow_agent,
event_agent_mcp, Code Workspace) runs on Agent Runtime and Cloud Run jobs, so locally its tests are the way to
exercise it, or the `gcp-dev` profile against the development project.

```mermaid
flowchart LR
  B[Browser<br/>localhost:3000] --> UI[sdlc-ui :3000<br/>SDLC_AUTH=local]
  UI -- AG-UI --> UA[user-agent :8085<br/>local runtime]
  UI -- HTTP API --> M[user-agent-mcp :8080<br/>identity: trusted_header]
  UA -- MCP --> M
  M --> K[knowledge-search :8083<br/>hash embeddings]
  UA -. "Gemini (your ADC)" .-> V[(Vertex AI)]
  M -.-> C[(.data/config<br/>published bundles)]
  M -.-> S[(.data/store<br/>artifacts, secrets)]
  K -.-> KD[(.data/knowledge)]
```

## Prerequisites

| Tool | Version | Used for |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | current | The Python workspace (Python 3.12 is installed by uv) |
| Docker with Compose v2 | current | The local stack |
| Node.js | 24 | sdlc_ui |
| git | any | Tests of code_workspace and the control repository |
| gcloud CLI | current | Gemini for user_agent (Application Default Credentials); not needed for tests |
| Terraform | ≥ 1.9 | Only for [Google Cloud](gcp-deployment.md) |

```sh
uv sync --all-packages         # all workspace members and dev tools into .venv (plain `uv sync` skips the members)
cd sdlc_ui && npm ci && cd ..  # the UI's dependencies
```

## Tests and checks

Run these before every commit; CI runs the same.

```sh
uv run ruff check . && uv run ruff format --check .
uv run pytest                                   # every Python component and library
(cd sdlc_ui && npm run typecheck && npm test)   # the UI
uv run sdlc-config validate --env local         # after any change under config/
uv run python tools/okf_bundle.py build && uv run python tools/okf_bundle.py lint   # after any change under spec/
uv run mkdocs build --strict                    # the documentation site
```

Each component also tests on its own: `cd <component> && uv run pytest`. The tests fake every Google Cloud and
provider API; none needs credentials.

## 1. Configure the local environment

The access model lives in `config/` ([Configuration](configuration/README.md)). Per-environment files are
git-ignored; start from the example:

```sh
cp -r config/env/example config/env/local
```

Then, in `config/env/local/`:

- `identity.yaml`: `mode: trusted_header` (local only: callers send `X-SDLC-Surface` instead of proving
  themselves), your email domain in `allowed_domains`, and `callers` for `sdlc_ui` and `user_agent` (any value;
  they are not checked in this mode).
- `users.yaml`: your email with the teams you want, for example `you@example.test: {teams: [payments]}`.
- `teams/*.yaml`: real repositories and Jira projects if you want to use them with your own connections.
- `sources/*.yaml`: keep `platform-spec` (a folder source, no credentials); remove the private ones or provide
  `INGEST_SECRET_<NAME>` tokens.

Validate, then publish a bundle into the folder the services read and activate it:

```sh
uv run sdlc-config validate --env local
uv run sdlc-config publish  --env local --to .data/config --activate
```

## 2. Build the knowledge store

```sh
EMBEDDINGS=hash uv run sdlc-knowledge-ingest --env local --config .data/config --out .data/knowledge --no-extract
```

The hash embedder needs no cloud access; search quality is lower than with Vertex AI embeddings but the shape is
the same.

## 3. Start the stack

```sh
# Connection secrets are encrypted with this key; keep it in your shell, never in a file.
export DATA_ENCRYPTION_KEY=$(python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())")
gcloud auth application-default login           # Gemini for user_agent
# compose/local.env: set SDLC_LOCAL_USER_ID, SDLC_LOCAL_USER_EMAIL (a user in users.yaml) and GOOGLE_CLOUD_PROJECT

docker compose --env-file compose/local.env up --build user-agent-mcp knowledge-search user-agent sdlc-ui
```

Open <http://localhost:3000>. On Windows, set `GCLOUD_CONFIG_DIR=%APPDATA%/gcloud` so your credentials are
mounted.

| Service | Port | Notes |
|---|---|---|
| sdlc-ui | 3000 | `SDLC_AUTH=local`: a fixed user stands in for IAP |
| user-agent-mcp | 8080 | `curl -H "X-SDLC-Surface: sdlc_ui" -H "X-SDLC-User-Id: 1001" -H "X-SDLC-User-Email: you@example.test" localhost:8080/api/me` |
| a2a-router | 8082 | Needs `CONFIG_SOURCE`, `PUBLIC_URL`, `AGENT_URL` and `STORE_DIR`; not part of the default local flow |
| knowledge-search | 8083 | Reads `.data/knowledge` |
| event-gateway | 8084 | Needs `CONFIG_SOURCE`, `PUBLIC_URL`, `AGENT_URL`, `EVENTS_DIR` and `TASKS_MODE=inline`; exits otherwise (fail closed) |
| user-agent | 8085 | Agent Runtime's request shape at `/v1/local` |
| event-agent-mcp | 8081 | Needs `CONFIG_SOURCE` and `STORE_MOUNT_PATH`; exits otherwise |

All services publish on `127.0.0.1` only. `.data/` is git-ignored.

### The `gcp-dev` profile

Runs the same containers against the development project's configuration bucket, with your gcloud credentials:

```sh
cp compose/gcp-dev.env.example compose/gcp-dev.env   # git-ignored; fill in the project and CONFIG_SOURCE=gs://<config bucket>
docker compose --env-file compose/gcp-dev.env up --build user-agent-mcp user-agent sdlc-ui
```

## Working on a component

| Component | Run it on its own |
|---|---|
| user_agent_mcp | `CONFIG_SOURCE=.data/config STORE_MOUNT_PATH=.data/store uv run sdlc-user-agent-mcp` |
| user_agent | `SDLC_MCP_URL=http://127.0.0.1:8080/mcp SDLC_CALLER_AUTH=none uv run python -m user_agent` |
| sdlc_ui | `cd sdlc_ui && SDLC_ENV=local SDLC_AUTH=local SDLC_LOCAL_USER_ID=1001 SDLC_LOCAL_USER_EMAIL=you@example.test SDLC_AGENT_URL=http://127.0.0.1:8085/v1/local SDLC_AGENT_AUTH=none SDLC_MCP_URL=http://127.0.0.1:8080 SDLC_MCP_AUTH=none npm run dev` |
| knowledge_search | `KNOWLEDGE_PATH=.data/knowledge CALLER_AUTH=none EMBEDDINGS=hash ALLOWED_CALLERS=x uv run sdlc-knowledge-search` |
| config | `uv run sdlc-config --help` |

Each component's README has its variables and endpoints.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Every request answers 503 "configuration unavailable" (audited as `config_unavailable`) | No active bundle in `CONFIG_SOURCE`: publish with `--activate`, and check `SDLC_ENV` matches the bundle's environment |
| 401 from user_agent_mcp | `identity.yaml` is not `trusted_header`, your domain is not allowed, or the user is in `blocked.yaml` |
| A tool is missing from the chat | The surface does not list its tool group, or nobody gives you the group: `uv run sdlc-config validate` warns about groups given to no one |
| `knowledge_unavailable` | `KNOWLEDGE_SEARCH_URL` is empty, or the store in `.data/knowledge` was not built |
| user_agent cannot reach Gemini | Application Default Credentials are not mounted (`GCLOUD_CONFIG_DIR`) or `GOOGLE_CLOUD_PROJECT` is empty |
| `connection_save` fails | `DATA_ENCRYPTION_KEY` is not set in the shell that started Compose |
