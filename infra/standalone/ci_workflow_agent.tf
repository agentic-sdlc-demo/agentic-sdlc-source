# ci_workflow_agent on Agent Runtime (components ci-workflow-agent, agent-runtime; DEC-0007, DEC-0015), deployed from
# its package as user_agent is (agent_runtime/source.tar.gz and engine.json). It runs as the event agents' service
# account, the system identity, which event_agent_mcp knows as the `event_agents` caller; the event gateway starts
# runs on it. Created once ci_workflow_agent_package is set. operations_agent has its own engine (operations_agent.tf).

locals {
  ci_workflow_agent_on     = var.ci_workflow_agent_package != ""
  ci_workflow_agent_engine = local.ci_workflow_agent_on ? jsondecode(file("${var.ci_workflow_agent_package}/agent_runtime/engine.json")) : null
  ci_workflow_agent_name   = local.ci_workflow_agent_on ? google_vertex_ai_reasoning_engine.ci_workflow_agent[0].id : ""
}

resource "google_project_iam_member" "event_agents_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${local.sa["event_agents"]}"
}

# Sessions on Agent Runtime: granted outright beside aiplatform.user, after the engines were refused their own
# session store (403 on aiplatform.sessions.*, from 2026-12-05) although aiplatform.user includes those permissions.
resource "google_project_iam_member" "event_agents_sessions" {
  project = var.project_id
  role    = "roles/aiplatform.sessionUser"
  member  = "serviceAccount:${local.sa["event_agents"]}"
}

resource "google_vertex_ai_reasoning_engine" "ci_workflow_agent" {
  count        = local.ci_workflow_agent_on ? 1 : 0
  display_name = "sdlc-ci-workflow-agent-${var.env}"
  description  = local.ci_workflow_agent_engine.description
  region       = var.region
  labels       = { git_commit = local.ci_workflow_agent_engine.commit, env = var.env }

  spec {
    agent_framework = local.ci_workflow_agent_engine.agent_framework
    class_methods   = jsonencode(local.ci_workflow_agent_engine.class_methods)
    service_account = local.sa["event_agents"]

    source_code_spec {
      inline_source {
        source_archive = filebase64("${var.ci_workflow_agent_package}/agent_runtime/source.tar.gz")
      }
      python_spec {
        version           = local.ci_workflow_agent_engine.python_version
        entrypoint_module = local.ci_workflow_agent_engine.entrypoint_module
        entrypoint_object = local.ci_workflow_agent_engine.entrypoint_object
        requirements_file = local.ci_workflow_agent_engine.requirements_file
      }
    }

    deployment_spec {
      env {
        name  = "SDLC_MCP_URL"
        value = "${local.event_agent_mcp_url}/mcp"
      }
      env {
        name  = "SDLC_MCP_AUDIENCE" # event_agent_mcp's PUBLIC_URL
        value = local.event_agent_mcp_url
      }
      env {
        name  = "SDLC_CALLER_AUTH"
        value = "id_token"
      }
      env {
        name  = "SDLC_MCP_TIMEOUT" # workspace_run waits for the Code Workspace job
        value = "1300"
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

  depends_on = [google_project_iam_member.event_agents_vertex, google_project_iam_member.telemetry]
}
