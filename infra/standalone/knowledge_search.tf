# Knowledge Search on Cloud Run (component knowledge-search; DEC-0022, DEC-0026): internal ingress only, called only
# by user_agent_mcp. It reads the published store from the knowledge bucket and loads a new one without a restart;
# its image holds no knowledge. Created once knowledge_search_image is set.

locals {
  knowledge_search_on  = var.knowledge_search_image != ""
  knowledge_search_url = local.run_url["knowledge-search"]
  knowledge_callers    = ["user_agent_mcp"]
}

resource "google_project_iam_member" "knowledge_search_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user" # query embeddings
  member  = "serviceAccount:${local.sa["knowledge_search"]}"
}

resource "google_storage_bucket_iam_member" "knowledge_search" {
  bucket = google_storage_bucket.knowledge.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["knowledge_search"]}"
}

resource "google_cloud_run_v2_service" "knowledge_search" {
  count               = local.knowledge_search_on ? 1 : 0
  name                = "knowledge-search"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = false

  template {
    service_account = local.sa["knowledge_search"]

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.knowledge_search_image
      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }
      env {
        name  = "SDLC_ENV"
        value = var.env
      }
      env {
        name  = "PUBLIC_URL"
        value = local.knowledge_search_url
      }
      env {
        name  = "ALLOWED_CALLERS"
        value = join(",", [for c in local.knowledge_callers : local.sa[c]])
      }
      env {
        name  = "EMBEDDINGS"
        value = "vertex"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "VERTEX_LOCATION"
        value = var.region
      }
      env {
        name  = "KNOWLEDGE_STORE"
        value = "gs://${google_storage_bucket.knowledge.name}"
      }
      env {
        name  = "KNOWLEDGE_REFRESH_SECONDS"
        value = tostring(var.knowledge_refresh_seconds)
      }
      startup_probe {
        http_get {
          path = "/healthz"
        }
      }
      liveness_probe {
        http_get {
          path = "/healthz"
        }
      }
    }
  }

  depends_on = [google_project_iam_member.knowledge_search_vertex, google_storage_bucket_iam_member.knowledge_search]
}

resource "google_cloud_run_v2_service_iam_member" "knowledge_search_invokers" {
  for_each = local.knowledge_search_on ? toset(local.knowledge_callers) : toset([])
  name     = google_cloud_run_v2_service.knowledge_search[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.sa[each.value]}"
}
