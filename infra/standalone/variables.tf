# Shared ---------------------------------------------------------------------------------------------------------------

variable "project_id" {
  description = "Google Cloud project of this environment."
  type        = string
}

variable "env" {
  description = "Environment name: SDLC_ENV, resource names unless name_prefix is set, and the configuration's config/env/<env>/."
  type        = string
}

variable "name_prefix" {
  description = "Prefix of resource names. Empty: sdlc-<env>. Service account ids (<prefix>-interactive-agents is the longest) have at most 30 characters, so a long env needs a shorter prefix, such as sdlc-stg for an env named staging."
  type        = string
  default     = ""
  validation {
    condition     = length(var.name_prefix != "" ? var.name_prefix : "sdlc-${var.env}") + length("-interactive-agents") <= 30
    error_message = "<prefix>-interactive-agents would be longer than 30 characters, the limit of a service account id: set a shorter name_prefix."
  }
}

variable "region" {
  description = "Region of every regional resource (NFR-HOST-005)."
  type        = string
  default     = "europe-west3"
}

variable "subnet_cidr" {
  description = "Range of the platform subnet (Direct VPC egress to internal-only services, Cloud NAT to the internet)."
  type        = string
  default     = "10.10.0.0/24"
}

variable "team_artifact_retention_days" {
  description = "Days after which each version of a team artifact (artifacts/teams/) is deleted (DEC-0030)."
  type        = number
  default     = 30
}

variable "artifact_retention_days" {
  description = "Days after which objects under artifacts/users/, artifacts/system/, events/ and a2a/ are deleted (FR-ART-003)."
  type        = number
  default     = 7
}

# Images and packages: each empty value means "not deployed yet", so components can be applied one by one, each by
# its own pipeline. Images: <region>-docker.pkg.dev/<project>/<prefix>/<component>:<commit> (output
# image_repository), built from the component's package folder. Agents: the path of the agent's package folder,
# which holds agent_runtime/source.tar.gz and agent_runtime/engine.json.

variable "user_agent_mcp_image" {
  type    = string
  default = ""
}

variable "event_agent_mcp_image" {
  type    = string
  default = ""
}

variable "knowledge_search_image" {
  type    = string
  default = ""
}

variable "knowledge_ingest_image" {
  type    = string
  default = ""
}

variable "sdlc_ui_image" {
  type    = string
  default = ""
  validation {
    condition     = var.sdlc_ui_image == "" || var.user_agent_package != ""
    error_message = "sdlc_ui needs user_agent's engine: set user_agent_package too (README, step 7)."
  }
}

variable "a2a_router_image" {
  type    = string
  default = ""
  validation {
    condition     = var.a2a_router_image == "" || var.user_agent_package != ""
    error_message = "The A2A router needs user_agent's engine: set user_agent_package too (README, step 7)."
  }
}

variable "event_gateway_image" {
  description = "event_gateway's image; the event runner job runs it too."
  type        = string
  default     = ""
  validation {
    condition     = var.event_gateway_image == "" || var.ci_workflow_agent_package != ""
    error_message = "The event gateway needs ci_workflow_agent's engine: set ci_workflow_agent_package too (README, step 7)."
  }
}

variable "code_workspace_image" {
  type    = string
  default = ""
}

variable "user_agent_package" {
  description = "Path of user_agent's package folder (agentic-sdlc-<commit>/user_agent)."
  type        = string
  default     = ""
  validation {
    condition     = var.user_agent_package == "" || fileexists("${var.user_agent_package}/agent_runtime/engine.json")
    error_message = "user_agent_package must be user_agent's package folder (../user_agent), holding agent_runtime/engine.json."
  }
}

variable "ci_workflow_agent_package" {
  description = "Path of ci_workflow_agent's package folder (agentic-sdlc-<commit>/ci_workflow_agent)."
  type        = string
  default     = ""
  validation {
    condition     = var.ci_workflow_agent_package == "" || fileexists("${var.ci_workflow_agent_package}/agent_runtime/engine.json")
    error_message = "ci_workflow_agent_package must be ci_workflow_agent's package folder (../ci_workflow_agent), holding agent_runtime/engine.json."
  }
}

variable "operations_agent_package" {
  description = "Path of operations_agent's package folder (agentic-sdlc-<commit>/operations_agent). Set: its engine, named in the event gateway's AGENT_URLS, and event_agent_mcp's read roles (DEC-0030)."
  type        = string
  default     = ""
  validation {
    condition     = var.operations_agent_package == "" || fileexists("${var.operations_agent_package}/agent_runtime/engine.json")
    error_message = "operations_agent_package must be operations_agent's package folder (../operations_agent), holding agent_runtime/engine.json."
  }
}

# user_agent_mcp, event_agent_mcp ------------------------------------------------------------------------------------

variable "user_agent_mcp_ingress" {
  description = "user_agent on Agent Runtime reaches user_agent_mcp over its public URL (no private path yet): ALL, with Cloud Run invoker IAM and the caller check in the application."
  type        = string
  default     = "INGRESS_TRAFFIC_ALL"
}

variable "event_agent_mcp_ingress" {
  description = "As user_agent_mcp_ingress, for the event agents' engine."
  type        = string
  default     = "INGRESS_TRAFFIC_ALL"
}

# sdlc_ui ------------------------------------------------------------------------------------------------------------

variable "sdlc_ui_users" {
  description = "Who may pass IAP to sdlc_ui (user:, group: or domain: members)."
  type        = list(string)
  default     = []
}

variable "iap_oauth_client_id" {
  description = "IAP's own OAuth client, for users outside the project's organisation; its secret is the latest version of <prefix>-iap-oauth-client-secret, added first. Empty: the Google-managed client."
  type        = string
  default     = ""
}

# Knowledge ----------------------------------------------------------------------------------------------------------

variable "knowledge_refreshers" {
  description = "Members (user:, group:) who may start the knowledge ingest job by hand."
  type        = list(string)
  default     = []
}

variable "knowledge_refresh_schedule" {
  description = "When the knowledge ingest job runs on its own (cron, in knowledge_refresh_time_zone). Empty: by hand only."
  type        = string
  default     = "0 3 * * *"
}

variable "knowledge_refresh_time_zone" {
  type    = string
  default = "Europe/Berlin"
}

variable "knowledge_refresh_seconds" {
  description = "How often Knowledge Search checks the knowledge bucket for a newly published store."
  type        = number
  default     = 300
}

# Agents -------------------------------------------------------------------------------------------------------------

variable "agent_model" {
  type    = string
  default = "gemini-3.8-flash"
}

variable "review_model" {
  description = "The reviewers' model."
  type        = string
  default     = "gemini-3.5-flash"
}

variable "model_location" {
  description = "Vertex AI location of the models (NFR-HOST-005)."
  type        = string
  default     = "eu"
}

# Operations (DEC-0030) ----------------------------------------------------------------------------------------------

variable "ops_alerts_enabled" {
  description = "Cloud Monitoring's webhook channel to the event gateway and the operations alert policies. Turn on only once the webhook-google-cloud secret has a version and the event gateway is deployed."
  type        = bool
  default     = false
}

variable "ops_latency_threshold_ms" {
  description = "p95 request latency of a Cloud Run service above which the operations alert opens."
  type        = number
  default     = 5000
}

variable "ops_error_ratio_threshold" {
  description = "Share of 5xx responses of a Cloud Run service above which the operations alert opens."
  type        = number
  default     = 0.05
}
