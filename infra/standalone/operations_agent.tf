# operations_agent on Agent Runtime and its operations (component operations-agent; DEC-0030), deployed from its
# package as ci_workflow_agent is (agent_runtime/source.tar.gz and engine.json). It runs as the event agents' service
# account, the system identity; the event gateway starts its runs through AGENT_URLS. Created once
# operations_agent_package is set, which also gives event_agent_mcp its read roles (logs, metrics, traces, Cloud Run, and
# Artifact Registry: Cloud Run reports a revision's image by digest, and the commit is a tag of the image or its index).
#
# Cloud Monitoring alerts reach the event gateway's /webhooks/google_cloud through one webhook channel. The policies
# cover every Cloud Run service and job of the project; the gateway keeps only the ones a team declares in
# systems.google_cloud, and each policy names its event in its user labels (sdlc_event, sdlc_action). Created once
# ops_alerts_enabled is set, after a version is added to the webhook-google-cloud secret (README, step 7).

locals {
  operations_agent_on     = var.operations_agent_package != ""
  operations_agent_engine = local.operations_agent_on ? jsondecode(file("${var.operations_agent_package}/agent_runtime/engine.json")) : null
  operations_agent_name   = local.operations_agent_on ? google_vertex_ai_reasoning_engine.operations_agent[0].id : ""

  ops_alerts = var.ops_alerts_enabled && local.event_gateway_on
  # A failed event-runner execution is often an operations run itself: alerting on it could start runs without end.
  ops_job_filter = "resource.type=\"cloud_run_job\" AND resource.labels.job_name!=\"${local.event_runner_name}\""
  system_events  = "logName=\"projects/${var.project_id}/logs/cloudaudit.googleapis.com%2Fsystem_event\""
}

resource "google_vertex_ai_reasoning_engine" "operations_agent" {
  count        = local.operations_agent_on ? 1 : 0
  display_name = "sdlc-operations-agent-${var.env}"
  description  = local.operations_agent_engine.description
  region       = var.region
  labels       = { git_commit = local.operations_agent_engine.commit, env = var.env }

  spec {
    agent_framework = local.operations_agent_engine.agent_framework
    class_methods   = jsonencode(local.operations_agent_engine.class_methods)
    service_account = local.sa["event_agents"]

    source_code_spec {
      inline_source {
        source_archive = filebase64("${var.operations_agent_package}/agent_runtime/source.tar.gz")
      }
      python_spec {
        version           = local.operations_agent_engine.python_version
        entrypoint_module = local.operations_agent_engine.entrypoint_module
        entrypoint_object = local.operations_agent_engine.entrypoint_object
        requirements_file = local.operations_agent_engine.requirements_file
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
        name  = "SDLC_MCP_TIMEOUT"
        value = "120"
      }
      env {
        name  = "SDLC_AGENT_MODEL"
        value = var.agent_model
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

# event_agent_mcp's ops_read tools; the tools limit every read to the run's team's declared services and jobs.
resource "google_project_iam_member" "event_agent_mcp_ops_read" {
  for_each = toset(local.operations_agent_on ? [
    "roles/logging.viewer", "roles/monitoring.viewer", "roles/cloudtrace.user", "roles/run.viewer",
    "roles/artifactregistry.reader",
  ] : [])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${local.sa["event_agent_mcp"]}"
}

# The webhook channel ----------------------------------------------------------------------------------------------

data "google_secret_manager_secret_version" "webhook_google_cloud" {
  count  = local.ops_alerts ? 1 : 0
  secret = local.secret_id["webhook-google-cloud"]
}

resource "google_monitoring_notification_channel" "event_gateway" {
  count        = local.ops_alerts ? 1 : 0
  display_name = "${local.prefix} event gateway (operations_agent)"
  type         = "webhook_basicauth"
  labels = {
    url      = "${local.event_gateway_url}/webhooks/google_cloud"
    username = "cloud-monitoring" # not checked; the password is the gateway's WEBHOOK_SECRET_GOOGLE_CLOUD
  }
  sensitive_labels {
    password = data.google_secret_manager_secret_version.webhook_google_cloud[0].secret_data
  }
}

# Metric alerts: opened and closed incidents of one service ---------------------------------------------------------

resource "google_monitoring_alert_policy" "service_5xx" {
  count                 = local.ops_alerts ? 1 : 0
  display_name          = "${local.prefix} Cloud Run 5xx ratio"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.event_gateway[0].id]
  user_labels           = { sdlc_event = "alert" }
  documentation {
    content = "The share of 5xx responses of a Cloud Run service is above ${var.ops_error_ratio_threshold * 100}% for 5 minutes. operations_agent triages it for the team that declares the service (DEC-0030)."
  }
  conditions {
    display_name = "5xx ratio above ${var.ops_error_ratio_threshold * 100}%"
    condition_threshold {
      filter             = "resource.type=\"cloud_run_revision\" AND metric.type=\"run.googleapis.com/request_count\" AND metric.labels.response_code_class=\"5xx\""
      denominator_filter = "resource.type=\"cloud_run_revision\" AND metric.type=\"run.googleapis.com/request_count\""
      comparison         = "COMPARISON_GT"
      threshold_value    = var.ops_error_ratio_threshold
      duration           = "300s"
      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
        group_by_fields      = ["resource.labels.service_name", "resource.labels.location"]
      }
      denominator_aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
        group_by_fields      = ["resource.labels.service_name", "resource.labels.location"]
      }
      trigger {
        count = 1
      }
    }
  }
  alert_strategy {
    auto_close = "1800s"
  }
}

resource "google_monitoring_alert_policy" "service_latency" {
  count                 = local.ops_alerts ? 1 : 0
  display_name          = "${local.prefix} Cloud Run p95 latency"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.event_gateway[0].id]
  user_labels           = { sdlc_event = "alert" }
  documentation {
    content = "The p95 request latency of a Cloud Run service is above ${var.ops_latency_threshold_ms} ms for 5 minutes. operations_agent triages it for the team that declares the service (DEC-0030)."
  }
  conditions {
    display_name = "p95 latency above ${var.ops_latency_threshold_ms} ms"
    condition_threshold {
      filter          = "resource.type=\"cloud_run_revision\" AND metric.type=\"run.googleapis.com/request_latencies\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.ops_latency_threshold_ms
      duration        = "300s"
      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_PERCENTILE_95"
        group_by_fields      = ["resource.labels.service_name", "resource.labels.location"]
      }
      trigger {
        count = 1
      }
    }
  }
  alert_strategy {
    auto_close = "1800s"
  }
}

# Log-based alerts: one notification per event (at most one per 5 minutes per policy), never a closing one ---------

resource "google_monitoring_alert_policy" "revision_ready" {
  count                 = local.ops_alerts ? 1 : 0
  display_name          = "${local.prefix} Cloud Run revision ready"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.event_gateway[0].id]
  user_labels           = { sdlc_event = "deployment", sdlc_action = "ready" }
  documentation {
    content = "A new Cloud Run revision became ready. operations_agent checks the deployment after a wait (DEC-0030)."
  }
  conditions {
    display_name = "Revision ready"
    condition_matched_log {
      filter = "${local.system_events} AND resource.type=\"cloud_run_revision\" AND protoPayload.status.message=~\"Ready condition status changed to True for Revision\""
    }
  }
  alert_strategy {
    notification_rate_limit {
      period = "300s"
    }
    notification_prompts = ["OPENED"]
    auto_close           = "1800s"
  }
}

resource "google_monitoring_alert_policy" "revision_failed" {
  count                 = local.ops_alerts ? 1 : 0
  display_name          = "${local.prefix} Cloud Run revision failed"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.event_gateway[0].id]
  user_labels           = { sdlc_event = "deployment", sdlc_action = "failed" }
  documentation {
    content = "A Cloud Run revision failed to become ready. operations_agent looks for the cause in its logs (DEC-0030)."
  }
  conditions {
    display_name = "Revision not ready"
    condition_matched_log {
      filter = "${local.system_events} AND resource.type=\"cloud_run_revision\" AND protoPayload.status.message=~\"Ready condition status changed to False for Revision\""
    }
  }
  alert_strategy {
    notification_rate_limit {
      period = "300s"
    }
    notification_prompts = ["OPENED"]
    auto_close           = "1800s"
  }
}

resource "google_monitoring_alert_policy" "job_failed" {
  count                 = local.ops_alerts ? 1 : 0
  display_name          = "${local.prefix} Cloud Run job execution failed"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.event_gateway[0].id]
  user_labels           = { sdlc_event = "job_execution", sdlc_action = "failed" }
  documentation {
    content = "An execution of a Cloud Run job failed. operations_agent looks for the cause in its logs (DEC-0030). The event runner's own executions are left out."
  }
  conditions {
    display_name = "Execution failed"
    condition_matched_log {
      filter = "${local.system_events} AND ${local.ops_job_filter} AND protoPayload.status.message=~\"Execution [a-z0-9-]+ has failed\""
      label_extractors = {
        execution_name = "REGEXP_EXTRACT(protoPayload.status.message, \"Execution ([a-z0-9-]+) has failed\")"
      }
    }
  }
  alert_strategy {
    notification_rate_limit {
      period = "300s"
    }
    notification_prompts = ["OPENED"]
    auto_close           = "1800s"
  }
}
