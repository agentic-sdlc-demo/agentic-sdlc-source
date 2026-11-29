# a2a_router

The one A2A entry point to user_agent, for Gemini Enterprise and every other surface that speaks A2A
([component](../spec/components/a2a-router.md), [DEC-0017](../spec/decisions/DEC-0017.md)). Cloud Run service,
public; every request but the agent card and health needs a valid user token.

- `GET /.well-known/agent-card.json`: the agent card. One JSON-RPC interface at `PUBLIC_URL/` for A2A 1.0 and v0.3
  (Gemini Enterprise speaks v0.3; a client asks for 1.0 with `A2A-Version: 1.0`), streaming, and an OAuth 2.0 scheme
  with Google's endpoints and the `openid email` scopes.
- `POST /`: A2A JSON-RPC (send and stream a message, get and cancel a task).
  - **Who.** The bearer token must be the user's Google token, issued to an OAuth client listed under
    `identity.clients.<surface>` for a surface marked `a2a: true`, of an account in an allowed domain and not blocked
    (`sdlc_identity`, mode `oauth`). Anything else gets 401, audited with its reason.
  - **A turn.** The A2A conversation (`contextId`) is one user_agent session of that user, created with their email
    and `sdlc_surface` in its state. user_agent then narrows the tools to that surface's in user_agent_mcp. The router
    calls Agent Runtime with its own service account; the user's token goes no further.
  - **Workflow questions.** A question from a workflow (review findings, a feature's approval, a merge, a built
    change) is reported as `input-required` with the question as short text. The next message in that conversation
    answers it.
- Tasks and conversations live under `a2a/` of the artifact bucket (`STORE_BUCKET`), each user's under their own ID,
  so a task waiting on the user is found again after the service scaled to zero.

Build and test from this folder: `uv run pytest`.

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8082` | Port to listen on (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment name; the active bundle must be for it |
| `CONFIG_SOURCE` | - | Published configuration: `gs://<configuration bucket>` or a folder; required |
| `PUBLIC_URL` | - | The router's URL, published in the agent card; required |
| `AGENT_URL` | - | user_agent's engine: `https://<region>-aiplatform.googleapis.com/v1/projects/<p>/locations/<r>/reasoningEngines/<id>`; required |
| `AGENT_AUTH` | `google` | `google` (the router's access token), or `none` against a local runtime |
| `STORE_BUCKET` | - | The artifact bucket, for `a2a/`; `STORE_DIR`, a folder, in the local environment only |
| `SDLC_UI_URL` | - | sdlc_ui's URL, linked from a long workflow question |
| `CONFIG_REFRESH_SECONDS` | `30` | How often the active bundle is re-checked |
| `LOG_LEVEL` | `INFO` | Minimum log level |
