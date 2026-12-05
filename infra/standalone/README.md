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
| `event_agent_mcp.tf` | event_agent_mcp (Cloud Run) |
| `knowledge_search.tf` | Knowledge Search (Cloud Run, internal) |
| `knowledge_ingest.tf` | The knowledge ingest job (Cloud Run job) and its schedule |
| `code_workspace.tf` | The Code Workspace job (Cloud Run job) |
| `event_gateway.tf` | The event gateway (Cloud Run) and the event runner job |
| `sdlc_ui.tf` | sdlc_ui (Cloud Run behind IAP) |
| `a2a_router.tf` | The A2A router (Cloud Run) |
| `user_agent.tf` | user_agent (Agent Runtime) |
| `ci_workflow_agent.tf` | ci_workflow_agent (Agent Runtime) |
| `variables.tf`, `outputs.tf`, `versions.tf` | Inputs, outputs, provider (local state; `backend.tf.example` for a bucket) |

## Deploying a new project

From `agentic-sdlc-<commit>/terraform/`, with `gcloud auth application-default login` as a project owner:

1. Once per project: `gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com
   iap.googleapis.com --project <project>` and `gcloud beta services identity create --service=iap.googleapis.com
   --project <project>` (IAP's service agent, sdlc_ui's only invoker).
2. `cp terraform.tfvars.example terraform.tfvars`; set `project_id` and `env`. `terraform init`, then
   `terraform apply`: the shared resources only.
3. Secrets: add a version to each secret in `terraform output secrets` that the deployed components read
   (`gcloud secrets versions add <secret> --data-file=-`).
4. Configuration: write `config/env/<env>/` with the accounts in `terraform output identity_callers`, stage it
   (`tools/stage_build.py --config-env <env>`) and copy `config/<env>/store/` to `terraform output config_bucket`.
5. Images: build each Cloud Run component from its package folder and push it to `terraform output image_repository`
   (`docker build -t <repository>/<component>:<commit> ../<component> && docker push ...`).
6. Set the image and package variables and apply, in this order: user_agent_mcp, knowledge_search, knowledge_ingest,
   `user_agent_package`, sdlc_ui, a2a_router; then event_agent_mcp, code_workspace, `ci_workflow_agent_package`,
   event_gateway. Agent Runtime engines take several minutes to build.

Staging the same commit again replaces this folder's Terraform files and keeps `*.tfvars`, state, plans,
`backend.tf` and `.terraform/`. A new commit is a new package folder: bring them over, or keep the state in a
bucket (`backend.tf.example`). Never commit `terraform.tfvars`, plans or state. The IAP OAuth client's secret, when used, is in the state.
