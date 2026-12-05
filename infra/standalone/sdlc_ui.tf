# sdlc_ui on Cloud Run behind IAP (component sdlc-ui; DEC-0010). IAP lets in var.sdlc_ui_users; its service agent is
# the only invoker, so every request has passed IAP. sdlc_ui verifies IAP's signed assertion, queries user_agent on
# Agent Runtime and calls user_agent_mcp. Created once sdlc_ui_image is set and user_agent is deployed.

locals {
  sdlc_ui_on   = var.sdlc_ui_image != "" && local.user_agent_on
  sdlc_ui_name = "sdlc-ui"
}

resource "google_project_iam_member" "sdlc_ui_agent_runtime" {
  project = var.project_id
  role    = "roles/aiplatform.user" # query user_agent's engine
  member  = "serviceAccount:${local.sa["sdlc_ui"]}"
}

resource "google_cloud_run_v2_service" "sdlc_ui" {
  count                = local.sdlc_ui_on ? 1 : 0
  name                 = local.sdlc_ui_name
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_ALL"
  deletion_protection  = false
  iap_enabled          = true
  invoker_iam_disabled = false

  template {
    service_account = local.sa["sdlc_ui"]
    timeout         = "900s" # a chat run streams through this service for as long as the agent works

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.sdlc_ui_image
      resources {
        limits = { cpu = "1", memory = "512Mi" }
      }
      env {
        name  = "SDLC_ENV"
        value = var.env
      }
      env {
        name  = "SDLC_AUTH"
        value = "iap"
      }
      env {
        name  = "SDLC_IAP_AUDIENCE"
        value = "/projects/${data.google_project.this.number}/locations/${var.region}/services/${local.sdlc_ui_name}"
      }
      env {
        name  = "SDLC_AGENT_URL"
        value = "${local.agent_api}/${local.user_agent_name}"
      }
      env {
        name  = "SDLC_MCP_URL"
        value = local.user_agent_mcp_url
      }
      dynamic "env" {
        for_each = local.event_gateway_on ? [local.event_gateway_url] : []
        content {
          name  = "SDLC_EVENTS_URL" # the Events page: simulated events (FR-TRIG-006, DEC-0016)
          value = env.value
        }
      }
      startup_probe {
        http_get {
          path = "/api/healthz"
        }
      }
    }
  }

  depends_on = [google_project_iam_member.sdlc_ui_agent_runtime]
}

# IAP's service agent is the only invoker. It exists once created (README: gcloud beta services identity create).
resource "google_cloud_run_v2_service_iam_member" "sdlc_ui_iap" {
  count    = local.sdlc_ui_on ? 1 : 0
  name     = google_cloud_run_v2_service.sdlc_ui[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-iap.iam.gserviceaccount.com"
}

resource "google_iap_web_cloud_run_service_iam_member" "sdlc_ui_users" {
  for_each               = local.sdlc_ui_on ? toset(var.sdlc_ui_users) : toset([])
  project                = var.project_id
  location               = var.region
  cloud_run_service_name = google_cloud_run_v2_service.sdlc_ui[0].name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = each.value
}

# IAP signs in with our own OAuth client when one is given (the Google-managed client admits only accounts of the
# project's own organisation). Redirect URI: https://iap.googleapis.com/v1/oauth/clientIds/<client id>:handleRedirect.
data "google_secret_manager_secret_version" "iap_oauth_client" {
  count   = local.sdlc_ui_on && var.iap_oauth_client_id != "" ? 1 : 0
  project = var.project_id
  secret  = local.secret_id["iap-oauth-client-secret"]
}

resource "google_iap_settings" "sdlc_ui" {
  count = local.sdlc_ui_on && var.iap_oauth_client_id != "" ? 1 : 0
  name  = "projects/${data.google_project.this.number}/iap_web/cloud_run-${var.region}/services/${local.sdlc_ui_name}"

  access_settings {
    oauth_settings {
      client_id     = var.iap_oauth_client_id
      client_secret = data.google_secret_manager_secret_version.iap_oauth_client[0].secret_data
    }
  }

  depends_on = [google_cloud_run_v2_service.sdlc_ui]
}
