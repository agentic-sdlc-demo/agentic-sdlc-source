output "project_id" {
  value = var.project_id
}

output "image_repository" {
  description = "Where the pipelines push images: <repository>/<component>:<commit>."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "service_accounts" {
  description = "Service account email per component."
  value       = local.sa
}

output "config_bucket" {
  description = "Copy a package's config/<env>/store/ to its root to activate the configuration."
  value       = google_storage_bucket.config.name
}

output "artifact_bucket" {
  value = google_storage_bucket.artifacts.name
}

output "knowledge_bucket" {
  value = google_storage_bucket.knowledge.name
}

output "secrets" {
  description = "Secret Manager secrets whose versions are added by hand."
  value       = local.secret_id
}

# The environment's config/env/<env>/identity.yaml names these accounts as callers (DEC-0010).
output "identity_callers" {
  value = {
    sdlc_ui      = [local.sa["sdlc_ui"]]
    user_agent   = [local.sa["interactive_agents"]]
    event_agents = [local.sa["event_agents"]]
  }
}

output "urls" {
  description = "Cloud Run URLs (known before the services exist)."
  value = {
    sdlc_ui               = local.run_url["sdlc-ui"]
    a2a_router_agent_card = "${local.a2a_router_url}/.well-known/agent-card.json"
    user_agent_mcp        = local.user_agent_mcp_url
    event_agent_mcp       = local.event_agent_mcp_url
    knowledge_search      = local.knowledge_search_url
    event_gateway         = local.event_gateway_url
    github_webhook        = "${local.event_gateway_url}/webhooks/github"
    google_cloud_webhook  = "${local.event_gateway_url}/webhooks/google_cloud" # Cloud Monitoring's channel (DEC-0030)
  }
}

output "agent_engines" {
  description = "Agent Runtime engines (empty until deployed)."
  value = {
    user_agent        = local.user_agent_name
    ci_workflow_agent = local.ci_workflow_agent_name
    operations_agent  = local.operations_agent_name
  }
}

output "jobs" {
  value = {
    code_workspace   = local.code_workspace_job
    event_runner     = local.event_runner_job
    knowledge_ingest = "${local.prefix}-knowledge-ingest"
  }
}
