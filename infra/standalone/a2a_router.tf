# The A2A router on Cloud Run (component a2a-router; DEC-0017): the one A2A endpoint for Gemini Enterprise and other
# A2A surfaces. Public: every request but the agent card and health is checked in the application (the user's Google
# token, issued to a client declared for an A2A surface). It calls user_agent's engine as itself and keeps its tasks
# under a2a/ of the artifact bucket. Created once a2a_router_image is set and user_agent is deployed.

locals {
  a2a_router_on  = var.a2a_router_image != "" && local.user_agent_on
  a2a_router_url = local.run_url["a2a-router"]
  a2a_prefix     = "a2a/"
}

resource "google_project_iam_member" "a2a_router_agent_runtime" {
  project = var.project_id
  role    = "roles/aiplatform.user" # query user_agent's engine
  member  = "serviceAccount:${local.sa["a2a_router"]}"
}

resource "google_storage_bucket_iam_member" "a2a_router_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["a2a_router"]}"
}

resource "google_storage_bucket_iam_member" "a2a_router_records" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${local.sa["a2a_router"]}"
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
  name                = "a2a-router"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = local.sa["a2a_router"]
    timeout         = "3600s" # a turn streams until user_agent ends it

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
        value = local.config_source
      }
      env {
        name  = "PUBLIC_URL"
        value = local.a2a_router_url
      }
      env {
        name  = "AGENT_URL"
        value = "${local.agent_api}/${local.user_agent_name}"
      }
      env {
        name  = "STORE_BUCKET"
        value = google_storage_bucket.artifacts.name
      }
      env {
        name  = "SDLC_UI_URL"
        value = local.run_url["sdlc-ui"]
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
