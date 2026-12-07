# Standalone Terraform

The Terraform of a whole environment, deployed from a build package rather than from the repository: Cloud Run
services and jobs from the images the components' pipelines build, and the agents on Agent Runtime from their
packages' source archives ([Build Packaging](../../spec/components/build-packaging.md), DEC-0028). It is copied into
every package as `agentic-sdlc-<commit>/terraform/`. The development environment's own Terraform is `infra/gcp/`.

One root module: `shared.tf` holds what every component builds on; each other file is one component and its own
access. A component is created only once its image or package variable is set, so each component's pipeline sets its
own variable and applies.

| File | Resources |
|---|---|
| `shared.tf` | APIs, one service account per component, telemetry roles, Artifact Registry, VPC with Cloud NAT, the configuration, artifact and knowledge buckets, Secret Manager secrets and their readers |
| `user_agent_mcp.tf` | user_agent_mcp (Cloud Run) and its bucket access and invokers |
| `event_agent_mcp.tf` | event_agent_mcp (Cloud Run), with the system's and the teams' artifacts |
| `knowledge_search.tf` | Knowledge Search (Cloud Run, internal) |
| `knowledge_ingest.tf` | The knowledge ingest job (Cloud Run job) and its schedule |
| `code_workspace.tf` | The Code Workspace job (Cloud Run job) |
| `event_gateway.tf` | The event gateway (Cloud Run) and the event runner job, with each event agent's engine in `AGENT_URLS` |
| `sdlc_ui.tf` | sdlc_ui (Cloud Run behind IAP) |
| `a2a_router.tf` | The A2A router (Cloud Run) |
| `user_agent.tf` | user_agent (Agent Runtime) |
| `ci_workflow_agent.tf` | ci_workflow_agent (Agent Runtime) |
| `operations_agent.tf` | operations_agent (Agent Runtime), event_agent_mcp's read roles, Cloud Monitoring's webhook channel and alert policies (DEC-0030) |
| `build_images.sh` | Builds and pushes the Cloud Run components' images from the package folders |
| `variables.tf`, `outputs.tf`, `versions.tf` | Inputs, outputs, provider (local state; `backend.tf.example` for a bucket) |

## Deploying a new project

Stage a package from a clean commit, with the environment's configuration (`config/env/<env>/` names the service
accounts that `terraform output identity_callers` prints: `sdlc-<env>-sdlc-ui`, `sdlc-<env>-interactive-agents` and
`sdlc-<env>-event-agents` at `<project>.iam.gserviceaccount.com`):

```sh
uv sync --all-packages        # once per workspace: the tools import the workspace libraries
uv run python tools/stage_build.py --all --config-env <env>
cd .build/agentic-sdlc-<commit>/terraform
```

Every step below runs from that folder, with `gcloud auth login` and `gcloud auth application-default login` as a
project owner. Announce each apply with its plan, and apply only the reviewed plan file.

1. **Once per project.** Enable what Terraform needs before it can enable the rest:

   ```sh
   gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com iap.googleapis.com --project <project>
   ```

2. **Variables and state.** State lives in a bucket, under the environment's name:

   ```sh
   cp terraform.tfvars.example terraform.tfvars     # set project_id and env
   cp backend.tf.example backend.tf
   terraform init -backend-config="bucket=<state bucket>" -backend-config="prefix=<env>"
   ```

   Turn on versioning in the state bucket to recover an earlier state:
   `gcloud storage buckets update gs://<state bucket> --versioning`.

3. **Shared resources.** With no image or package set, the plan holds only `shared.tf` and the components' access
   grants (about 100 resources: service accounts, buckets, empty secrets, Artifact Registry, VPC with Cloud NAT, APIs):

   ```sh
   terraform plan -out=<env>.tfplan
   terraform apply <env>.tfplan
   ```

4. **Configuration.** Activate the package's bundle:

   ```sh
   gcloud storage cp --recursive "../config/<env>/store/*" "gs://$(terraform output -raw config_bucket)/"
   ```

5. **Secrets.** Before a component is deployed, add a version to each secret it reads (`terraform output secrets`):

   ```sh
   printf '%s' '<value>' | gcloud secrets versions add sdlc-<env>-<name> --data-file=- --project <project>
   ```

   | Component | Secrets |
   |---|---|
   | user_agent_mcp | `data-encryption-key` |
   | event_agent_mcp | `system-pat-github`, `system-pat-jira` |
   | code_workspace | `system-pat-github` |
   | event_gateway | `webhook-github`, `system-pat-github`; `webhook-google-cloud` (a random value) before `ops_alerts_enabled` |
   | sdlc_ui | `sdlc-ui-oauth-client`, `sdlc-ui-cookie-key` |

6. **Images.** Build each Cloud Run component from its package folder and push it to
   `terraform output image_repository`, tagged with the package's commit:

   ```sh
   ./build_images.sh                      # every Cloud Run component in the package
   ./build_images.sh user_agent_mcp       # or some of them; --no-push builds only
   ```

   It prints each image's `terraform.tfvars` line. `PYTHON_INDEX_URL` and `NPM_CONFIG_REGISTRY`, when set, are
   passed as build arguments (a private package index and npm registry). By hand, per component:
   `docker build --platform linux/amd64 -t <repository>/<image>:<commit> ../<component> && docker push ...`.

7. **Components, one at a time.** Set the variable in `terraform.tfvars`, then plan and apply as in step 3. sdlc_ui and
   the A2A router need `user_agent_package`, and the event gateway `ci_workflow_agent_package` (the plan refuses them
   otherwise):

   1. `user_agent_mcp_image`, `knowledge_search_image`, `knowledge_ingest_image`.
   2. `user_agent_package = "../user_agent"`: the Agent Runtime engine takes several minutes to build.
      `terraform output agent_engines` shows `projects/<project>/locations/<region>/reasoningEngines/<id>`.
   3. sdlc_ui: first create IAP's service agent, its only invoker
      (`gcloud beta services identity create --service=iap.googleapis.com --project <project>`), then set
      `sdlc_ui_image` and `sdlc_ui_users`.
   4. `a2a_router_image`.
   5. `event_agent_mcp_image` and `code_workspace_image`, then `ci_workflow_agent_package = "../ci_workflow_agent"`,
      then `event_gateway_image`.
   6. Operations (DEC-0030): `operations_agent_package = "../operations_agent"`, which also gives event_agent_mcp
      read access to the project's logs, metrics, traces, Cloud Run resources and images, and names the engine in the
      gateway's `AGENT_URLS`. Then add a random version to `webhook-google-cloud` and set `ops_alerts_enabled = true`:
      one webhook channel to the gateway's `/webhooks/google_cloud` and five alert policies (5xx ratio, p95 latency,
      revision ready, revision failed, job execution failed; the event runner left out). The gateway keeps only the
      services and jobs a team declares in `systems.google_cloud` of the configuration, and the system identity
      needs the `ops_read` and `ops_write` tool groups there.

## Local files

Staging the same commit again replaces this folder's Terraform files and keeps `*.tfvars`, state, plans,
`backend.tf` and `.terraform/`. A new commit is a new package folder: copy `terraform.tfvars` and `backend.tf` over
and run `terraform init` again with the same backend settings. Never commit `terraform.tfvars`, plans or state. The
IAP OAuth client's secret, when used, is in the state.
