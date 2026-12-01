# sdlc_ui

The web UI and its backend-for-frontend in one container ([sdlc_ui](../spec/components/sdlc-ui.md); NFR-ARCH-001,
[DEC-0010](../spec/decisions/DEC-0010.md)): chat with user_agent (CopilotKit over an AG-UI stream), the user's chats,
artifacts and connections, and simulated events. Next.js on Node.js 24, behind Identity-Aware Proxy on Cloud Run.

## Architecture

```mermaid
flowchart LR
  B[Browser] -- "IAP (Google sign-in)" --> N
  subgraph sdlc_ui["sdlc_ui container"]
    N[Next.js pages] --> API[API routes<br/>withUser: verify IAP assertion]
    API --> CK[CopilotKit runtime<br/>AG-UI agent]
  end
  CK -- "access token; session of the user" --> UA[user_agent engine]
  API -- "ID token + X-SDLC-User-*" --> M[user_agent_mcp HTTP API]
  API -- "ID token + user" --> GW[event_gateway /simulate]
```

- **Identity** (`lib/identity.ts`): the user's account ID and email from IAP's signed assertion, verified on every
  request; locally (`SDLC_ENV=local`) a fixed user instead. Every API route goes through `withUser`.
- **Chat** (`lib/chat.ts`, `lib/events.ts`): an AG-UI agent that streams user_agent's answer from Agent Runtime for
  the verified user. A chat is the user's runtime session; nothing is stored in this process, and reopening a chat
  replays its history. Tool calls render as cards (`lib/toolcards.ts`); workflow questions as answerable cards.
- **Backends** (`lib/backends.ts`): Agent Runtime with this service's access token; user_agent_mcp's HTTP API and the
  event gateway with its ID token and the user in `X-SDLC-User-Id` / `X-SDLC-User-Email`.
- **Workspace** (`components/WorkspaceShell.tsx`, `WorkspaceContext.tsx`, `ChatView.tsx`): the sidebar (chat search,
  starred chats, team scope, theme), the home screen with starter prompts (`lib/starters.ts`) and the connections
  summary (`lib/connections.ts`). Chats started on another surface carry its name (`lib/client.ts`). Each starter
  names the tools its workflow starts from (`needs`) and is offered only when `/api/me` (with `?team=` for a team's
  scope) lists all of them; that only hides dead ends, user_agent_mcp still authorizes every call. A new chat is
  named after what the user typed (`title` on `POST /api/chats`, kept as the session's `sdlc_title`).
- **Font**: Roboto (variable, Latin, OFL-1.1) from the pinned `@fontsource-variable/roboto` package through
  `next/font/local`, so the build fetches nothing beyond npm.
- **No telemetry** (`instrumentation.ts`): CopilotKit's usage telemetry is off. `register()` sets
  `COPILOTKIT_TELEMETRY_DISABLED=true` when a server instance starts (dev, `next start`, the image), before any
  request; the runtime passes it on to CopilotKit's browser code (`telemetryDisabled` in `/api/copilotkit/info`).
  Nothing to set per environment.
- **Artifact comments** (`lib/artifactComments.ts`): the user comments on a selection or lines of an artifact and
  attaches one artifact to a chat. The next message carries the artifact's name and all its comments; user_agent
  reads the artifact with `artifact_read`. Once sent, the comments are cleared from the browser.

The browser keeps a little per user, in `localStorage` under keys scoped by the user's account ID; nothing of it
reaches a backend except in a message the user sends:

| Key | What it holds |
|---|---|
| `sdlc_theme` | `light` or `dark`; unset follows the OS |
| `sdlc_starred_chats:<user_id>` | Starred chat IDs |
| `sdlc_session_artifacts:<user_id>` | The artifact attached to each chat (one per chat) |
| `sdlc_artifact_comments:<user_id>` | Artifact comments not yet sent in a chat |

| Page or route | What it is |
|---|---|
| `/` | Chat, with the user's chats |
| `/artifacts` | The user's artifacts (`/api/artifacts`, `/api/artifacts/[name]`) |
| `/connections`, `/connections/[provider]` | Connections and the secure entry page for a token (`/api/connections…`, `…/test`) |
| `/events` | Simulated events ([DEC-0016](../spec/decisions/DEC-0016.md)), only for members of `simulation.teams` (`/api/events`) |
| `/api/copilotkit` | The CopilotKit runtime |
| `/api/chats`, `/api/chats/[id]` | The user's sessions; `POST {team?, title?}` starts one |
| `/api/me`, `/api/healthz` | Identity and effective access (`?team=` for a team's scope); health |

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `3000` | Port (Cloud Run sets it) |
| `SDLC_ENV` | - | Environment; `local` allows the local settings below |
| `SDLC_AUTH` | `iap` | `iap`, or `local` with `SDLC_LOCAL_USER_ID` and `SDLC_LOCAL_USER_EMAIL` |
| `SDLC_IAP_AUDIENCE` | - | `/projects/<number>/locations/<region>/services/sdlc-ui` |
| `SDLC_AGENT_URL` | - | user_agent's engine URL, or the local runtime `http://user-agent:8085/v1/local` |
| `SDLC_AGENT_AUTH` | `google` | `none` locally |
| `SDLC_MCP_URL` | - | user_agent_mcp's URL |
| `SDLC_MCP_AUTH` | `id_token` | `none` locally (user_agent_mcp in `trusted_header` mode) |
| `SDLC_EVENTS_URL` | - | The event gateway's URL; unset hides the Events page |
| `SDLC_EVENTS_AUTH` | `id_token` | `none` locally |

## Build and test

```sh
cd sdlc_ui
npm ci
npm run typecheck && npm test && npm run build
docker build -t sdlc-ui .        # this folder is the build context
```

## Run locally

```sh
docker compose --env-file compose/local.env up --build user-agent-mcp user-agent sdlc-ui   # from the repository root
# or, with user_agent_mcp and user_agent already running:
SDLC_ENV=local SDLC_AUTH=local SDLC_LOCAL_USER_ID=1001 SDLC_LOCAL_USER_EMAIL=you@example.test \
SDLC_AGENT_URL=http://127.0.0.1:8085/v1/local SDLC_AGENT_AUTH=none \
SDLC_MCP_URL=http://127.0.0.1:8080 SDLC_MCP_AUTH=none npm run dev
```

Open <http://localhost:3000>. The local user must be in `config/env/local/users.yaml`.

## Deploy to Google Cloud

Terraform: [infra/gcp/sdlc_ui.tf](../infra/gcp/sdlc_ui.tf). Runs as `sdlc-dev-sdlc-ui` behind IAP; `sdlc_ui_users`
may pass it, and each user must also be in `users.yaml`.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -t $REPO/sdlc-ui:$TAG sdlc_ui && docker push $REPO/sdlc-ui:$TAG
# infra/gcp/dev.tfvars: sdlc_ui_image = "$REPO/sdlc-ui:$TAG" (needs agent_engine)
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

After the first apply, set `sdlc_ui_url` to `terraform output -raw sdlc_ui_url` so user_agent_mcp's connection links
point at it.
