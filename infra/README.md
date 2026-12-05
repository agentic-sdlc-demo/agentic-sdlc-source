# infra

Terraform for the Google Cloud environments ([GCP Foundation](../spec/components/gcp-foundation.md)). Only the
development environment (`dev`, resource prefix `sdlc-dev`) exists. `gcp/` is the development environment's; `standalone/` deploys a whole
environment from a build package, agents included, and is copied into every package as `terraform/`
([standalone/README.md](standalone/README.md), DEC-0028). Step-by-step deployment:
[Deploying to Google Cloud](../docs/gcp-deployment.md).

## What it creates

```mermaid
flowchart TB
  subgraph Project["Google Cloud project (europe-west3)"]
    direction TB
    subgraph Run["Cloud Run"]
      S1[sdlc-ui + IAP]
      S2[a2a-router]
      S3[user-agent-mcp]
      S4[event-agent-mcp]
      S5[event-gateway]
      S6[knowledge-search · internal]
      J1[[sdlc-dev-event-runner job]]
      J2[[sdlc-dev-code-workspace job]]
    end
    subgraph Store["Storage"]
      B1[(config bucket)]
      B2[(artifacts bucket)]
      B3[(knowledge bucket)]
      AR[(Artifact Registry sdlc-dev)]
      SM[(Secret Manager sdlc-dev-*)]
    end
    NET[VPC + subnet + Cloud NAT]
    SA[One service account per component]
  end
  RE[Agent Runtime engines<br/>deployed by deploy.py, not Terraform]
```

| File | Resources |
|---|---|
| `main.tf` | APIs, one service account per component |
| `iam.tf` | Project roles (Vertex AI, Agent Runtime, telemetry) |
| `storage.tf` | Configuration and artifact buckets; per-prefix access of each MCP server |
| `secrets.tf` | Secret containers and who reads each (values are added by hand) |
| `registry.tf` | Artifact Registry repository |
| `network.tf` | VPC, subnet, router and NAT (Direct VPC egress) |
| `user_agent_mcp.tf` | user_agent_mcp and its invokers |
| `sdlc_ui.tf` | sdlc_ui, IAP settings and IAP users |
| `a2a_router.tf` | The A2A router |
| `knowledge.tf` | Knowledge bucket, knowledge_search, the refresh's permissions |
| `events.tf` | event_agent_mcp, the Code Workspace job, the event gateway and the event runner job |
| `outputs.tf`, `variables.tf`, `versions.tf` | Outputs, inputs, provider and backend |

A service or job is created only once its image variable is set; empty means "not yet".

## Usage

```sh
cd infra/gcp
cp dev.tfvars.example dev.tfvars                 # git-ignored: project, images, engines, users
cp dev.gcs.tfbackend.example dev.gcs.tfbackend   # git-ignored: the state bucket
terraform init -backend-config=dev.gcs.tfbackend
terraform fmt -check && terraform validate
terraform plan -var-file=dev.tfvars -out=dev.tfplan
terraform apply dev.tfplan                       # only after the plan is reviewed and approved
terraform output
```

Inputs: [Environment variables › Terraform inputs](../docs/environment-variables.md#terraform-inputs-infragcpdevtfvars).
Every `apply` is announced with what it changes and run only after approval. Never commit `dev.tfvars`,
`dev.gcs.tfbackend`, plan files or state.
