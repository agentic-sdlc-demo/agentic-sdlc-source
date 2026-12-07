# Deploying to Google Cloud

One Google Cloud project per environment, everything regional in `europe-west3`. Only the development environment
(`env = "dev"`, resource prefix `sdlc-dev`) exists today. Terraform in [infra/gcp](../infra/README.md) owns every
resource except the two Agent Runtime engines, which their `deploy.py` scripts create and update, and the values of
secrets, which people add by hand.

```mermaid
flowchart TB
  subgraph You["Your workstation"]
    T[terraform plan / apply]
    D[docker build + push]
    E[deploy.py x2]
    C[sdlc-config publish / activate]
    K[gcloud run jobs execute<br/>knowledge refresh]
  end
  subgraph GCP["Google Cloud project"]
    AR[(Artifact Registry<br/>sdlc-dev)]
    CR[Cloud Run services + jobs]
    RE[Agent Runtime engines]
    CB[(Configuration bucket)]
    SM[(Secret Manager)]
    KB[(Knowledge bucket)]
    SCH[Cloud Scheduler]
  end
  D --> AR
  T -- "images by tag" --> CR
  T --> SM
  E --> RE
  C --> CB
  K -- "ingest job" --> CR
  SCH -- "nightly" --> CR
  CR -- "ingest publishes" --> KB
  CR -. "knowledge-search reads" .-> KB
  CR -. reads .-> CB
```

## Before you start

- A Google Cloud project with billing, and an account with Owner (or the roles Terraform needs: Service Usage,
  IAM, Cloud Run, Storage, Secret Manager, Artifact Registry, Compute network, IAP admin).
- A Cloud Storage bucket for Terraform state.
- `gcloud auth login` and `gcloud auth application-default login`; `gcloud config set project <project>`.
- Docker, Terraform ≥ 1.9, uv.
- A Cloud Identity domain for users (federated from Entra ID or native).

Commit before you deploy: images and engines are labelled with the commit they were built from
(`git rev-parse --short=12 HEAD`). Deploy engines only from a clean checkout of that commit.

## 1. Foundations (Terraform, first apply)

```sh
cd infra/gcp
cp dev.tfvars.example dev.tfvars                 # project_id; leave every *_image and *_engine empty for now
cp dev.gcs.tfbackend.example dev.gcs.tfbackend   # bucket = "<state bucket>"; prefix "agentic-sdlc-v2/dev"
terraform init -backend-config=dev.gcs.tfbackend
terraform fmt -check && terraform validate
terraform plan -var-file=dev.tfvars -out=dev.tfplan
terraform apply dev.tfplan
```

With no images set, this creates the APIs, one service account per component, the configuration, artifact and
knowledge buckets, the Secret Manager secret containers, the Artifact Registry repository, the network and NAT.
Each service and job appears once its image variable is set. `terraform output` lists what later steps need
(`service_accounts`, `config_bucket`, `image_repository`, URLs).

Every `apply` is reviewed as a plan first; apply the saved plan file so what runs is what was reviewed.

## 2. Secrets

Terraform creates the containers only; add each value by hand. Only `iap-oauth-client-secret` and
`webhook-google-cloud` are read by Terraform itself, so their values are in the state.

```sh
printf '%s' "$VALUE" | gcloud secrets versions add sdlc-dev-<name> --data-file=-
```

| Secret `sdlc-dev-…` | Value | Read by |
|---|---|---|
| `data-encryption-key` | 32 random bytes, base64 (`python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`) | user_agent_mcp |
| `sdlc-ui-oauth-client`, `sdlc-ui-cookie-key` | Reserved for sdlc_ui's own sign-in | sdlc_ui |
| `iap-oauth-client-secret` | The secret of IAP's own OAuth client (`iap_oauth_client_id`); add it before setting that variable | Terraform (IAP settings) |
| `webhook-github` (and `-bitbucket`, `-jira`) | The webhook's shared secret, also set on the provider's webhook | event_gateway |
| `webhook-google-cloud` | A random password (`python -c "import secrets;print(secrets.token_urlsafe(32))"`) for Cloud Monitoring's webhook channel; add it before setting `ops_alerts_enabled` | event_gateway, Terraform (the channel) |
| `system-pat-github` (and `-bitbucket`) | The machine user's token: contents and pull requests read/write on the teams' repositories | event_agent_mcp, code_workspace, event_gateway |
| `system-pat-jira` | The system Jira account's API token (classic, unscoped; its email is `machine_users.jira_cloud`) | event_agent_mcp |

Services read `latest`; adding a version takes effect on their next start (new revision or job execution).

## 3. Configuration

```sh
cp -r config/env/example config/env/dev      # git-ignored
```

In `config/env/dev/`, `identity.yaml` uses `mode: caller_token` and lists the service accounts from
`terraform output service_accounts` as callers: `sdlc_ui` → the sdlc-ui account, `user_agent` → the
interactive-agents account, `event_agents` → the event-agents account, and `clients.gemini_enterprise` → the OAuth
client of the Gemini Enterprise agent. Fill in users, teams, sources and `system.yaml`
([samples](configuration/samples.md)). Then:

```sh
uv run sdlc-config validate --env dev
uv run sdlc-config diff     --env dev --base gs://<config bucket>@active   # what would change (after the first time)
uv run sdlc-config publish  --env dev --to gs://<config bucket>
uv run sdlc-config activate --env dev --to gs://<config bucket> --version <version printed by publish>
```

Services pick up a newly activated bundle within `CONFIG_REFRESH_SECONDS` (30 s), without a restart.

## 4. Images

```sh
gcloud auth configure-docker europe-west3-docker.pkg.dev
TAG=$(git rev-parse --short=12 HEAD)
REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev

docker build -f mcp_servers/user_agent_mcp/Dockerfile  -t $REPO/user-agent-mcp:$TAG  . && docker push $REPO/user-agent-mcp:$TAG
docker build -f mcp_servers/event_agent_mcp/Dockerfile -t $REPO/event-agent-mcp:$TAG . && docker push $REPO/event-agent-mcp:$TAG
docker build -f event_gateway/Dockerfile               -t $REPO/event-gateway:$TAG   . && docker push $REPO/event-gateway:$TAG
docker build -f a2a_router/Dockerfile                  -t $REPO/a2a-router:$TAG      . && docker push $REPO/a2a-router:$TAG
docker build -f code_workspace/Dockerfile              -t $REPO/code-workspace:$TAG  . && docker push $REPO/code-workspace:$TAG
docker build -f knowledge_ingest/Dockerfile            -t $REPO/knowledge-ingest:$TAG . && docker push $REPO/knowledge-ingest:$TAG
docker build -f knowledge_search/Dockerfile            -t $REPO/knowledge-search:$TAG . && docker push $REPO/knowledge-search:$TAG
docker build -t $REPO/sdlc-ui:$TAG sdlc_ui && docker push $REPO/sdlc-ui:$TAG   # its own folder is the context
```

Python images build from the repository root (they need `libs/`); sdlc_ui builds from `sdlc_ui/`. No image holds
knowledge: the ingest job publishes it to the knowledge bucket (step 7). Build only what changed.

## 5. Services, in dependency order

The first deployment goes in this order, because each step needs a URL or engine from the one before. Each step is:
set the variable in `dev.tfvars`, `terraform plan -var-file=dev.tfvars -out=dev.tfplan`, review, `terraform apply
dev.tfplan`.

| Step | Set in `dev.tfvars` | Creates |
|---|---|---|
| a | `user_agent_mcp_image` | user_agent_mcp |
| b | (run `interactive_agents/user_agent/deploy.py --env dev`, see step 6) then `agent_engine` | — |
| c | `sdlc_ui_image`, `sdlc_ui_users`, `sdlc_ui_url` (after the first apply prints it) | sdlc_ui behind IAP; user_agent_mcp gets its link |
| d | `event_agent_mcp_image`, `code_workspace_image` | event_agent_mcp, the Code Workspace job |
| e | (run `event_based_agents/ci_workflow_agent/deploy.py --env dev`) then `event_agent_engine`, `event_gateway_image` | event_gateway, the event runner job |
| f | `a2a_router_image` | a2a_router |
| g | `knowledge_ingest_image`, `knowledge_search_image` (then run step 7) | the knowledge ingest job and its schedule; knowledge_search; user_agent_mcp's knowledge settings |
| h | (run `event_based_agents/operations_agent/deploy.py --env dev`) then `operations_agent_engine` | `AGENT_URLS` naming it on the gateway and the event runner; event_agent_mcp's read roles (logs, metrics, Cloud Run) |
| i | (add `webhook-google-cloud`) then `ops_alerts_enabled = true` | Cloud Monitoring's webhook channel to the gateway, five alert policies (5xx ratio, p95 latency, revision ready, revision failed, job execution failed) and the gateway's `WEBHOOK_SECRET_GOOGLE_CLOUD` ([DEC-0030](../spec/decisions/DEC-0030.md)) |

After the first time, a change to one service is one build, one tag in `dev.tfvars`, one plan and apply.

## 6. Agent Runtime engines

```sh
uv run python interactive_agents/user_agent/deploy.py --env dev --dry-run     # stage and print only
uv run python interactive_agents/user_agent/deploy.py --env dev
uv run python event_based_agents/ci_workflow_agent/deploy.py --env dev
uv run python event_based_agents/operations_agent/deploy.py --env dev
```

Each script reads the project, its service account and the MCP server's URL (and for user_agent, the event
gateway's) from `terraform output`, stages the package with its libraries and skills under `.build/agent_runtime/`,
and creates or updates the engine named `sdlc-<package>-<env>` (`sdlc-user-agent-dev`, `sdlc-ci-workflow-agent-dev`, `sdlc-operations-agent-dev`). It prints the engine's resource
name for `agent_engine`, `event_agent_engine` or `operations_agent_engine`. It refuses an uncommitted tree; if other work is in progress in your checkout, deploy from a
clean worktree:

```sh
git worktree add --detach ../wt-deploy HEAD
cp -r infra/gcp/.terraform infra/gcp/dev.tfvars infra/gcp/dev.gcs.tfbackend ../wt-deploy/infra/gcp/
(cd ../wt-deploy && ../agentic-sdlc-v2/.venv/Scripts/python interactive_agents/user_agent/deploy.py --env dev)
git worktree remove --force ../wt-deploy
```

Skills ship inside the engine: a change under `skills/` needs the engine redeployed.

## 7. Knowledge refresh

The knowledge ingest job ingests the sources of the active configuration, starting from the published store, and
publishes the new store to the knowledge bucket (`stores/<id>/`, then `current.json`) only when every source
succeeded ([knowledge_ingest](../knowledge_ingest/README.md), [DEC-0026](../spec/decisions/DEC-0026.md)).
Knowledge Search loads it within `knowledge_refresh_seconds` (300), without a restart. It runs on its own at
`knowledge_refresh_schedule` (nightly at 03:00 Europe/Berlin; `""` for by hand only); members of
`knowledge_refreshers` start it by hand:

```sh
gcloud run jobs execute sdlc-dev-knowledge-ingest --region europe-west3 --wait
gcloud storage cat gs://$(terraform -chdir=infra/gcp output -raw knowledge_bucket)/current.json
```

Until the first run has published a store, Knowledge Search finds nothing.

## 8. Surfaces

- **sdlc_ui**: users and groups in `sdlc_ui_users` pass IAP; each must also be in `users.yaml` with an allowed
  domain. For users outside the project's organisation, add the client's secret to
  `sdlc-dev-iap-oauth-client-secret`, then set `iap_oauth_client_id`.
- **Gemini Enterprise**: register an A2A agent with the card at `terraform output -raw a2a_router_url` +
  `/.well-known/agent-card.json` and an OAuth client; put the client ID under `identity.clients.gemini_enterprise`
  and publish the configuration.
- **Webhooks**: point the provider's webhook at `terraform output -raw event_gateway_webhook_url` with the secret in
  `webhook-github`. Until then, members of `simulation.teams` can send simulated events from sdlc_ui's Events page.
- **Cloud Monitoring** (step i): the alert policies cover every Cloud Run service and job of the project except the
  event runner (a failed operations run must not start another); the gateway keeps only the services and jobs a team
  in the environment's `system.yaml` declares in `systems.google_cloud`, and the system identity needs `ops_read` and
  `ops_write`.

## 9. Check a deployment

```sh
terraform -chdir=infra/gcp output
gcloud run services list --region europe-west3
gcloud run jobs executions list --job sdlc-dev-event-runner --region europe-west3 --limit 5
gcloud logging read 'jsonPayload.log_type="sdlc_audit"' --freshness 30m --limit 50
```

Then sign in to sdlc_ui, open a chat and ask `whoami`; it should list your teams and tools.

## Routine changes

| Change | What to do |
|---|---|
| Code of a Cloud Run service or job | Commit, build and push its image, update the tag in `dev.tfvars`, plan, apply |
| user_agent, ci_workflow_agent or operations_agent code, or `skills/` | Commit, run its `deploy.py` from a clean checkout |
| `config/` | `validate`, `diff`, `publish`, `activate` (no deploy) |
| Knowledge (a source changed, or a new source) | Wait for the nightly run, or `gcloud run jobs execute sdlc-dev-knowledge-ingest` (no deploy) |
| A secret | `gcloud secrets versions add`; then a new revision for services (`terraform apply` with a new image, or `gcloud run services update <service> --revision-suffix <name>`, which leaves Terraform no drift), nothing for jobs; services name `version = "latest"` |
| Terraform (`infra/gcp`) | `fmt`, `validate`, plan, review, apply the saved plan |

## Known issues

### A new revision fails its startup probe while Cloud Storage mounts are slow

Seen on 2026-12-01 deploying user-agent-mcp `d96d9e30e611`.

- **Symptom:** `terraform apply` ends with `Error code 9 ... The user-provided container failed the configured
  startup probe checks`. The new revision (for example `user-agent-mcp-00019-ff7`) shows as not ready.
- **In the revision's logs:**
  - the app itself starts (`Application startup complete`, `configuration bundle ... active`);
  - but `STARTUP HTTP probe failed 3 times consecutively ... path "/healthz"`, with `Mount slowness detected: mount
    time 17.4s exceeded threshold 8s` for the Cloud Storage FUSE mounts (`artifacts/users/`, `secrets/users/`).
- **Cause:** the volume mounts took about 17 s, so the container started too late for the startup probe. The image
  is fine.
- **Effect:** none on users. Traffic stays on the previous ready revision. But Terraform has already recorded the
  new image, so a fresh plan shows **No changes** and a plain re-apply does nothing.
- **Workaround:** start a new revision with the same image:
  ```sh
  gcloud run services update user-agent-mcp --region europe-west3 --image <the same image>
  ```
  Then check `status.latestReadyRevisionName` and the traffic. Afterwards Terraform shows a harmless drift
  (`client = "gcloud"`, `client_version`), which the next apply to that service clears.
- **Fixed on 2026-12-02:** user_agent_mcp and event_agent_mcp, the two services with Cloud Storage mounts, now allow
  their startup probe 12 failures 10 s apart with a 3 s timeout, about 2 minutes instead of 30 s
  (`infra/gcp/user_agent_mcp.tf`, `infra/gcp/events.tf`). The workaround stays for a mount slower than that.

### Agent Runtime refuses an engine its own session store

Seen in development from 2026-12-05 13:00 UTC on the engines (user_agent, operations_agent): first about a third of
the calls, from 2026-12-07 03:00 UTC nearly all of them, so sdlc_ui's chat list answered 502.

- **Symptom:** a call to the engine (`async_list_sessions`, `async_create_session`, `async_stream_query`) fails with
  `Reasoning Engine Execution failed ... 403 PERMISSION_DENIED ... Permission 'aiplatform.sessions.list'` (or
  `sessions.get`, `sessionEvents.list`) `denied on resource ... reasoningEngines/<id>`. An event run's stream ends
  without the workflow's result.
- **Cause:** not found. The engines' service accounts held `roles/aiplatform.user`, which includes every
  `aiplatform.sessions.*` permission; no deny policy or IAM change preceded it; the same calls succeeded with a
  person's token; redeploying the engines did not help.
- **Fixed on 2026-12-07:** both engine service accounts (`interactive-agents`, `event-agents`) also hold
  `roles/aiplatform.sessionUser`, which grants the session permissions directly. The 403s stopped about two minutes
  after the grant (`infra/gcp/sdlc_ui.tf`, `infra/gcp/events.tf`; the standalone Terraform grants it too).
- **Also in place:** the event runner lets a new session settle (5 s), then tries a refused session or a stream that ends
  without a result again on the same session, after 10, 30 and 60 s. Only then does it record the run as failed
  (`no_result`) and fail the execution, so the job retries it and the resumable workflow continues
  ([event_gateway](../event_gateway/README.md)). sdlc_ui tries the engine three times before it answers 502.

### Cloud Run reports a revision's image by digest, and the commit tag is on its image index

- **Symptom:** a deployment check could not name the revision's commit, so `commit_comment` was refused
  (`constraint_denied`).
- **Cause:** Cloud Run's API gives every revision's image as `...@sha256:<digest>`. Docker's default build pushes an
  OCI image index (the amd64 image and an attestation manifest), and the commit tag points at the index, not at the
  image Cloud Run runs.
- **Handled:** event_agent_mcp looks for a tag on the digest, then reads the commit-tagged indexes of the package's
  last 20 versions for one that holds it (`roles/artifactregistry.reader`).

## Rolling back

- **A service**: set the previous image tag in `dev.tfvars`, plan, apply.
- **Configuration**: `uv run sdlc-config activate --env dev --to gs://<config bucket> --version <previous version>`
  (`sdlc-config show` lists versions and activations).
- **An engine**: check out the previous commit in a worktree and run its `deploy.py`.

## Tearing down

`terraform destroy -var-file=dev.tfvars` removes everything Terraform created, except buckets that still hold
objects (`force_destroy` is not set), so empty those first. Delete the Agent Runtime engines with
`gcloud` or the console; they are not in Terraform.
