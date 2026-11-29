# The A2A router on Cloud Run (component a2a-router; DEC-0017): the one A2A endpoint for Gemini Enterprise and every
# other surface that speaks A2A. Public, because third-party surfaces have no Google service identity: every request
# but the agent card and health is checked in the application (the user's Google token, issued to a client declared
# for an A2A surface). It calls user_agent's engine with its own service account and keeps its tasks under a2a/ of the
# artifact bucket. The service is created once its image and the agent engine exist (a2a_router_image, agent_engine).

locals {
  a2a_router_name = "a2a-router"
  a2a_router_url  = "https://${local.a2a_router_name}-${data.google_project.this.number}.${var.region}.run.app"
  a2a_router_on   = var.a2a_router_image != "" && var.agent_engine != ""
  a2a_prefix      = "a2a/"
}

resource "google_project_iam_member" "a2a_router_agent_runtime" {
  project = var.project_id
  role    = "roles/aiplatform.user" # query user_agent's engine
  member  = "serviceAccount:${google_service_account.component["a2a_router"].email}"
}

resource "google_storage_bucket_iam_member" "a2a_router_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.component["a2a_router"].email}"
}

resource "google_storage_bucket_iam_member" "a2a_router_records" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.component["a2a_router"].email}"
  condition {
    title       = "a2a-router-records"
    description = "Only the objects under ${local.a2a_prefix}"
    expression = join(" || ", [
      "resource.type == \"storage.googleapis.com/Bucket\"",
      "resource.name.startsWith(\"${local.artifact_objects}/${local.a2a_prefix}\")",
    ])
  }
}

resource "google_cloud_run_v2_service" "a2a_router" {
  count               = local.a2a_router_on ? 1 : 0
  name                = local.a2a_router_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.component["a2a_router"].email
    timeout         = "3600s" # a turn streams until user_agent ends it; workflows can take minutes

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.a2a_router_image
      resources {
        limits = { cpu = "1", memory = "512Mi" }
      }
      env {
        name  = "SDLC_ENV"
        value = var.env
      }
      env {
        name  = "CONFIG_SOURCE"
        value = "gs://${google_storage_bucket.config.name}"
      }
      env {
        name  = "PUBLIC_URL"
        value = local.a2a_router_url
      }
      env {
        name  = "AGENT_URL"
        value = "https://${var.region}-aiplatform.googleapis.com/v1/${var.agent_engine}"
      }
      env {
        name  = "STORE_BUCKET"
        value = google_storage_bucket.artifacts.name
      }
      env {
        name  = "SDLC_UI_URL"
        value = local.sdlc_ui_url
      }
      startup_probe {
        http_get {
          path = "/healthz"
        }
      }
    }
  }

  depends_on = [
    google_project_iam_member.a2a_router_agent_runtime,
    google_storage_bucket_iam_member.a2a_router_config,
    google_storage_bucket_iam_member.a2a_router_records,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "a2a_router_public" {
  count    = local.a2a_router_on ? 1 : 0
  name     = google_cloud_run_v2_service.a2a_router[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}
