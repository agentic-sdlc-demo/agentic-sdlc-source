# Shared resources of the environment: APIs, one service account per component, telemetry roles, the image
# repository, the network, the buckets and the secrets. Applied first; every component file builds on it.

locals {
  prefix = var.name_prefix != "" ? var.name_prefix : "sdlc-${var.env}"

  apis = [
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "cloudscheduler.googleapis.com",
    "compute.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "iap.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
  ]

  # One service account per component (NFR-SEC-006); event_agents is the system identity (both event agents).
  components = {
    sdlc_ui            = "${local.prefix}-sdlc-ui"
    a2a_router         = "${local.prefix}-a2a-router"
    user_agent_mcp     = "${local.prefix}-user-agent-mcp"
    event_agent_mcp    = "${local.prefix}-event-agent-mcp"
    interactive_agents = "${local.prefix}-interactive-agents"
    event_agents       = "${local.prefix}-event-agents"
    knowledge_search   = "${local.prefix}-knowledge-search"
    knowledge_ingest   = "${local.prefix}-knowledge-ingest"
    event_gateway      = "${local.prefix}-event-gateway"
    code_workspace     = "${local.prefix}-code-workspace"
  }
  sa = { for k, v in google_service_account.component : k => v.email }

  # Cloud Run's deterministic URLs, known before the services exist (callers' ID token audiences, PUBLIC_URL).
  run_url = { for name in ["sdlc-ui", "a2a-router", "user-agent-mcp", "event-agent-mcp", "knowledge-search", "event-gateway"] :
    name => "https://${name}-${data.google_project.this.number}.${var.region}.run.app"
  }
  agent_api = "https://${var.region}-aiplatform.googleapis.com/v1"

  config_source    = "gs://${google_storage_bucket.config.name}"
  artifact_objects = "projects/_/buckets/${google_storage_bucket.artifacts.name}/objects"
  # Cloud Storage FUSE lists a mounted prefix as a folder (only-dir mounts), checked against this name.
  artifact_folders = "projects/_/buckets/${google_storage_bucket.artifacts.name}/folders"
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

# Service accounts and telemetry -------------------------------------------------------------------------------------

resource "google_service_account" "component" {
  for_each     = local.components
  account_id   = each.value
  display_name = "${each.key} (${var.env})"
  description  = "Service identity of ${each.key}; holds only the roles that component needs."
  depends_on   = [google_project_service.apis]
}

# Every component writes structured logs, traces and metrics (NFR-OBS-001, NFR-AUD-002).
locals {
  telemetry_roles = ["roles/logging.logWriter", "roles/cloudtrace.agent", "roles/monitoring.metricWriter"]
  telemetry = {
    for pair in setproduct(keys(local.components), local.telemetry_roles) :
    "${pair[0]}/${pair[1]}" => { component = pair[0], role = pair[1] }
  }
}

resource "google_project_iam_member" "telemetry" {
  for_each = local.telemetry
  project  = var.project_id
  role     = each.value.role
  member   = "serviceAccount:${local.sa[each.value.component]}"
}

# Images -------------------------------------------------------------------------------------------------------------

# Every Cloud Run service's and job's image, pushed by the components' pipelines (NFR-OPS-001).
resource "google_artifact_registry_repository" "images" {
  repository_id = local.prefix
  location      = var.region
  format        = "DOCKER"
  description   = "Images of the agentic SDLC platform (${var.env})."
  depends_on    = [google_project_service.apis]
}

# Network ------------------------------------------------------------------------------------------------------------

# Direct VPC egress, so services reach internal-only ingress (knowledge_search); Cloud NAT for the connectors'
# calls to GitHub, Bitbucket, Jira and Confluence on the public internet.
resource "google_compute_network" "platform" {
  name                    = local.prefix
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "platform" {
  name                     = "${local.prefix}-${var.region}"
  network                  = google_compute_network.platform.id
  region                   = var.region
  ip_cidr_range            = var.subnet_cidr
  private_ip_google_access = true
}

resource "google_compute_router" "platform" {
  name    = "${local.prefix}-${var.region}"
  network = google_compute_network.platform.id
  region  = var.region
}

resource "google_compute_router_nat" "platform" {
  name                               = "${local.prefix}-${var.region}"
  router                             = google_compute_router.platform.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"

  subnetwork {
    name                    = google_compute_subnetwork.platform.id
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# Buckets ------------------------------------------------------------------------------------------------------------

# Configuration (FR-CFG-005): versioned; a person copies a package's config/<env>/store/ to its root to activate a
# bundle. Each component that reads it is granted access in its own file.
resource "google_storage_bucket" "config" {
  name                        = "${var.project_id}-${local.prefix}-config"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  depends_on = [google_project_service.apis]
}

# Artifacts (FR-ART-003, DEC-0006): users' artifacts and encrypted connection secrets, the system's runs, the event
# gateway's deliveries and the A2A router's tasks. Each component reaches only its own prefixes (IAM conditions in
# its own file).
resource "google_storage_bucket" "artifacts" {
  name                        = "${var.project_id}-${local.prefix}-artifacts"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  lifecycle_rule {
    condition {
      age            = var.artifact_retention_days
      matches_prefix = ["artifacts/users/", "artifacts/system/", "events/", "a2a/"]
    }
    action {
      type = "Delete"
    }
  }
  lifecycle_rule {
    condition {
      age            = var.team_artifact_retention_days
      matches_prefix = ["artifacts/teams/"] # team artifacts, each version (DEC-0030)
    }
    action {
      type = "Delete"
    }
  }
  depends_on = [google_project_service.apis]
}

# Knowledge (DEC-0026): published stores (stores/<id>/) and current.json naming the one Knowledge Search serves.
resource "google_storage_bucket" "knowledge" {
  name                        = "${var.project_id}-${local.prefix}-knowledge"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  depends_on                  = [google_project_service.apis]
}

# Secrets ------------------------------------------------------------------------------------------------------------

# Secret Manager (NFR-SEC-004): containers and their readers only; versions are added by hand, never by Terraform.
# Each reaches its services as an environment variable. Two are read by Terraform, so their values are in the
# Terraform state: iap-oauth-client-secret, which no service reads (sdlc_ui.tf), and webhook-google-cloud, the
# password of Cloud Monitoring's webhook channel, which the event gateway checks (operations_agent.tf, DEC-0030).
locals {
  secrets = {
    "data-encryption-key"     = ["user_agent_mcp"]
    "sdlc-ui-oauth-client"    = ["sdlc_ui"]
    "sdlc-ui-cookie-key"      = ["sdlc_ui"]
    "iap-oauth-client-secret" = []
    "webhook-github"          = ["event_gateway"]
    "webhook-bitbucket"       = ["event_gateway"]
    "webhook-jira"            = ["event_gateway"]
    "webhook-google-cloud"    = ["event_gateway"] # Cloud Monitoring's channel password; Terraform reads it too
    "system-pat-github"       = ["event_agent_mcp", "code_workspace", "event_gateway"]
    "system-pat-bitbucket"    = ["event_agent_mcp", "code_workspace"]
    "system-pat-jira"         = ["event_agent_mcp"]
  }
  secret_access = merge([
    for secret, readers in local.secrets : { for r in readers : "${secret}/${r}" => { secret = secret, reader = r } }
  ]...)
  secret_id = { for k, v in google_secret_manager_secret.platform : k => v.secret_id }
}

resource "google_secret_manager_secret" "platform" {
  for_each  = local.secrets
  secret_id = "${local.prefix}-${each.key}"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "readers" {
  for_each  = local.secret_access
  secret_id = google_secret_manager_secret.platform[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${local.sa[each.value.reader]}"
}
