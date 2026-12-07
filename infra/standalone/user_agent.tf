# user_agent on Agent Runtime (components user-agent, agent-runtime; DEC-0004, DEC-0010), deployed from its package:
# agent_runtime/source.tar.gz (the source archive, made as interactive_agents/user_agent/deploy.py makes it) and
# agent_runtime/engine.json (entry point, Python version, class methods, commit). It runs as the interactive agents'
# service account, which user_agent_mcp knows as the `user_agent` caller. Created once user_agent_package is set.

locals {
  user_agent_on     = var.user_agent_package != ""
  user_agent_engine = local.user_agent_on ? jsondecode(file("${var.user_agent_package}/agent_runtime/engine.json")) : null
  # The engine's resource name, projects/<project>/locations/<region>/reasoningEngines/<id>, for its callers.
  user_agent_name = local.user_agent_on ? google_vertex_ai_reasoning_engine.user_agent[0].id : ""
}

# Gemini and sessions on Vertex AI.
resource "google_project_iam_member" "interactive_agents_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${local.sa["interactive_agents"]}"
}

# Sessions on Agent Runtime: granted outright beside aiplatform.user, after the engines were refused their own
# session store (403 on aiplatform.sessions.*, from 2026-12-05) although aiplatform.user includes those permissions.
resource "google_project_iam_member" "interactive_agents_sessions" {
  project = var.project_id
  role    = "roles/aiplatform.sessionUser"
  member  = "serviceAccount:${local.sa["interactive_agents"]}"
}

resource "google_vertex_ai_reasoning_engine" "user_agent" {
  count        = local.user_agent_on ? 1 : 0
  display_name = "sdlc-user-agent-${var.env}"
  description  = local.user_agent_engine.description
  region       = var.region
  labels       = { git_commit = local.user_agent_engine.commit, env = var.env }

  spec {
    agent_framework = local.user_agent_engine.agent_framework
    class_methods   = jsonencode(local.user_agent_engine.class_methods)
    service_account = local.sa["interactive_agents"]

    source_code_spec {
      inline_source {
        source_archive = filebase64("${var.user_agent_package}/agent_runtime/source.tar.gz")
      }
      python_spec {
        version           = local.user_agent_engine.python_version
        entrypoint_module = local.user_agent_engine.entrypoint_module
        entrypoint_object = local.user_agent_engine.entrypoint_object
        requirements_file = local.user_agent_engine.requirements_file
      }
    }

    deployment_spec {
      env {
        name  = "SDLC_MCP_URL"
        value = "${local.user_agent_mcp_url}/mcp"
      }
      env {
        name  = "SDLC_MCP_AUDIENCE" # user_agent_mcp's PUBLIC_URL
        value = local.user_agent_mcp_url
      }
      env {
        name  = "SDLC_CALLER_AUTH"
        value = "id_token"
      }
      env {
        name  = "SDLC_MCP_TIMEOUT"
        value = "60"
      }
      env {
        name  = "SDLC_EVENTS_URL" # runs of ci_workflow_agent over A2A (DEC-0018); empty: none
        value = local.event_gateway_on ? local.event_gateway_url : ""
      }
      env {
        name  = "SDLC_AGENT_MODEL"
        value = var.agent_model
      }
      env {
        name  = "SDLC_REVIEW_MODEL"
        value = var.review_model
      }
      env {
        name  = "SDLC_MODEL_LOCATION"
        value = var.model_location
      }
    }
  }

  timeouts {
    create = "60m"
    update = "60m"
  }

  depends_on = [google_project_iam_member.interactive_agents_vertex, google_project_iam_member.telemetry]
}
