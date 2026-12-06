# user_agent_mcp

The MCP server for every call made **as a user**: from user_agent (sdlc_ui chats and Gemini Enterprise through the
A2A router) and from sdlc_ui's own pages. It identifies the user, decides from the active configuration which tools
they may use, acts on their behalf with their own connections, and audits every list, call and refusal
([component](../../spec/components/user-agent-mcp.md), [DEC-0002](../../spec/decisions/DEC-0002.md),
[DEC-0010](../../spec/decisions/DEC-0010.md)).

Cloud Run service; MCP revision 2026-07-28 over streamable HTTP, stateless (any instance serves any request).

## Architecture

```mermaid
flowchart LR
  UI[sdlc_ui] -- "HTTP API<br/>ID token + X-SDLC-User-*" --> H
  UA[user_agent engine] -- "MCP /mcp<br/>ID token + X-SDLC-User-*<br/>X-SDLC-Team, -Run-Id" --> H
  subgraph user_agent_mcp
    H[Identify<br/>sdlc_identity] --> D[Teams, roles, groups<br/>sdlc_directory]
    D --> P[Policy + rate limits<br/>sdlc_policy]
    P --> T[Tools]
    T --> AU[[Audit]]
  end
  CFG[(Active bundle<br/>CONFIG_SOURCE)] -.-> H & D & P
  T --> ST[(Artifact bucket<br/>artifacts/users/ID<br/>secrets/users/ID<br/>artifacts/teams/TEAM, read only)]
  T --> KS[knowledge_search]
  T -- "user's connection" --> GH[GitHub / Bitbucket]
  T -- "user's connection" --> JI[Jira]
  T -- "user's connection" --> CR[Team control repo]
```

- **Who.** Every request to `/mcp` and `/api/*` names its user as `identity.mode` requires:
  - `caller_token`: `X-SDLC-User-Id` and `X-SDLC-User-Email` from a service account under `identity.callers`
    (which names the surface), proven by its Google ID token for `PUBLIC_URL`;
  - `trusted_header` (local only): the same user headers plus `X-SDLC-Surface`, without proof;
  - `oauth` (off for now): the user's own Google token.
  Then the domain must be allowed and the user not blocked; anything else is 401.
- **What.** Only the tools of the surface's tool groups that the user is given, with per-user and per-team rate
  limits. A team run (`X-SDLC-Team`) keeps only that team's and everyone's grants, and knowledge reads only its
  sources ([DEC-0011](../../spec/decisions/DEC-0011.md)); a team the user is not in is 403.
- **Audit.** `log_type: sdlc_audit` records for every list, call and refusal, with `X-SDLC-Run-Id` and
  `X-SDLC-Step` when sent; never argument values or tokens.

## Tools

| Tools | What they do |
|---|---|
| `whoami` | The caller's identity, teams, user groups and effective access |
| `artifact_list`, `artifact_read`, `artifact_save`, `artifact_delete` | The user's own versioned artifacts under `artifacts/users/<user ID>/`; the list and `artifact_read` (with `team`, `GET /api/artifacts/<name>?team=<team>`) also reach the team artifacts of the user's teams under `artifacts/teams/<team>/`, read only, each read audited as `artifact.team_read` (DEC-0030) |
| `connection_list`, `connection_start`, `connection_revoke`, `connection_test` | The user's connections; `connection_start` links to sdlc_ui's secure entry page |
| `connection_save` | HTTP API only (`PUT /api/connections/{provider}`): AES-256-GCM encrypted under `secrets/users/<user ID>/` |
| `team_context`, `skill_get` | The run's team's instructions addendum, skill extensions, templates and skill catalog, and a team skill's package; only the call's own team, in its context (DEC-0020, DEC-0023) |
| `knowledge_search`, `knowledge_graph`, `knowledge_read`, `knowledge_sources` | Search, explore and read the sources the user (or the team run) may read: relayed to knowledge_mcp with the readable knowledge tags as the filter (DEC-0022) |
| `team_systems` | The run's team's Jira projects, Confluence spaces, repositories and control repository |
| `jira_get_issue`, `jira_search`, `jira_create_feature`, `jira_link_design` | The team's Jira as the user; a feature and its stories from an approved artifact |
| `repo_list`, `repo_read_file`, `repo_pull_requests` | The team's repositories as the user |
| `feature_open`, `feature_targets` | The feature approved in chat on `agentic-sdlc/feature/<control-id>`, and its target repositories ([DEC-0018](../../spec/decisions/DEC-0018.md)) |
| `control_publish`, `plan_publish` | The design and each `plan-<repo>.md`, approved in chat, committed to the feature's branch |
| `control_status`, `control_pull_requests` | Approvals, the feature's pull request and its state |
| `feature_finalize` | `[agentic-sdlc] <feature>` pull request into main, once every plan is approved |
| `record_publish`, `record_status` | An incident or bug record (a team artifact) the user confirmed in chat, committed as the user to `incidents/<fp>.md` or `bugs/<fp>.md` on `agentic-sdlc/<kind>/<fp>` with its pull request into main; where the record's pull request stands ([DEC-0030](../../spec/decisions/DEC-0030.md)) |

HTTP API for sdlc_ui, same identity, policy and audit: `GET /api/me`, `GET /api/artifacts`,
`GET|DELETE /api/artifacts/{name}`, `GET /api/connections`, `PUT|DELETE /api/connections/{provider}`,
`POST /api/connections/{provider}/test`. Public: `GET /healthz`, `GET /.well-known/oauth-protected-resource`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Port (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment; the active bundle must be for it |
| `CONFIG_SOURCE` | required | Published bundles: a folder, or `gs://<configuration bucket>[/prefix]` |
| `CONFIG_REFRESH_SECONDS` | `30` | How often `active.json` is re-read |
| `STORE_MOUNT_PATH` | required | Mount of the artifact bucket (a folder locally) |
| `PUBLIC_URL` | `http://localhost:$PORT` | Audience of callers' ID tokens; protected-resource metadata |
| `SDLC_UI_URL` | - | `connection_start` links to `<SDLC_UI_URL>/connections/<provider>` |
| `DATA_ENCRYPTION_KEY` | - | Base64 of 32 bytes (Secret Manager); without it secrets cannot be saved |
| `DATA_ENCRYPTION_KEY_VERSION` | `1` | Recorded with each encrypted secret |
| `KNOWLEDGE_SEARCH_URL` | - | Empty: knowledge tools answer `knowledge_unavailable` |
| `KNOWLEDGE_AUTH` | `id_token` | `none` only locally |
| `LOG_LEVEL` | `INFO` | Minimum log level |

Access itself (tool groups, surfaces, callers, teams) is in [config/](../../config/README.md).

## Build and test

```sh
cd mcp_servers/user_agent_mcp && uv run pytest
docker build -f mcp_servers/user_agent_mcp/Dockerfile -t user-agent-mcp .   # from the repository root
```

## Run locally

```sh
uv run sdlc-config publish --env local --to .data/config --activate        # identity mode trusted_header
export DATA_ENCRYPTION_KEY=$(python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())")
docker compose --env-file compose/local.env up --build user-agent-mcp
curl -H "X-SDLC-Surface: sdlc_ui" -H "X-SDLC-User-Id: 1001" -H "X-SDLC-User-Email: you@example.test" \
  http://localhost:8080/api/me
```

Or without Docker: `CONFIG_SOURCE=.data/config STORE_MOUNT_PATH=.data/store uv run sdlc-user-agent-mcp`.

## Deploy to Google Cloud

Terraform: [infra/gcp/user_agent_mcp.tf](../../infra/gcp/user_agent_mcp.tf). Runs as `sdlc-dev-user-agent-mcp`,
mounts only `artifacts/users/` and `secrets/users/` of the artifact bucket, and `artifacts/teams/` read only, reads `DATA_ENCRYPTION_KEY` from
Secret Manager. Only sdlc_ui's and the interactive agents' service accounts may invoke it.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -f mcp_servers/user_agent_mcp/Dockerfile -t $REPO/user-agent-mcp:$TAG . && docker push $REPO/user-agent-mcp:$TAG
# infra/gcp/dev.tfvars: user_agent_mcp_image = "$REPO/user-agent-mcp:$TAG"
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

Call it by hand (as one of `sdlc_ui_testers`):

```sh
URL=$(terraform -chdir=infra/gcp output -raw user_agent_mcp_url)
TOKEN=$(gcloud auth print-identity-token --impersonate-service-account=<sdlc_ui service account> --audiences=$URL --include-email)
curl -H "Authorization: Bearer $TOKEN" -H "X-SDLC-User-Id: <account ID>" -H "X-SDLC-User-Email: <email>" $URL/api/me
```

Cloud Run reserves paths ending in `z`, so `/healthz` is reachable only by its probes.

## Operations

- Audit: `gcloud logging read 'resource.labels.service_name="user-agent-mcp" AND jsonPayload.log_type="sdlc_audit"'`.
- 401 `auth.denied` with a reason: unknown caller, domain not allowed, blocked user; 503: no active configuration.
- A tool missing for a user: check the surface's groups and the user's grants with `whoami`, or `sdlc-config diff`.
